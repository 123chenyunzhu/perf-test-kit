# workorder-platform — load test report

Target: the `workorder-platform` backend (Spring Boot 3.5 + MyBatis-Plus + MySQL 8.4).
Goal: find the concurrency knee → prove where the bottleneck is → change one thing → re-measure under the
same conditions, so the claim carries its own evidence.

**Bottom line: the knee is at 200 concurrent users. Raising the HikariCP pool from the default 10 to 30,
measured three times per setting and taking medians: p95 319 → 61 ms (−81%), p50 105 → 35 ms (−67%),
throughput 170 → 186 RPS, connection queueing down to zero. The same run also surfaced — and fixed — a
write-path HTTP 500 caused by ticket numbers wrapping around into the unique index.**

![Paired re-measurement at 200 concurrent users](docs/img/paired-200.svg)

## 1. Environment

| Item | Value |
|---|---|
| Load generator / system under test | same machine: Ryzen 5 5600U (6 cores / 12 threads), 12 GB RAM, Windows 11 |
| JDK / framework | JDK 21, Spring Boot 3.5.16, Tomcat 10.1.55 (default `max-threads` 200) |
| Connection pool | HikariCP, `maximum-pool-size` default 10, `connection-timeout` 10 s |
| Database | MySQL 8.4.5 at 127.0.0.1:3307, InnoDB, 20k tickets |
| Load tool | locust 2.47.0, single process, `--headless` |

Running both roles on one box buys reproducibility and control, and costs you a clean absolute number: the
load generator, the JVM and MySQL fight over the same CPU. So **absolute values only mean something on this
machine; every conclusion below is a same-machine before/after comparison.** See §7.

## 2. Load model

`locustfile.py`: five tasks, weights 4:3:2:1:1, all authenticated, think time 0.5–1.5 s.

| Task | Request | Weight | Notes |
|---|---|---|---|
| Default page | `GET /api/tickets?page=N&size=20` | 4 | N in 1..20 |
| Status filter | `GET /api/tickets?status=...` | 3 | PENDING / IN_PROGRESS / RESOLVED |
| Keyword search | `GET /api/tickets?keyword=打印机` | 2 | hits ~1/8 of rows, triggers a COUNT |
| Detail | `GET /api/tickets/{id}` | 1 | real ids sampled from the database at start-up |
| Create | `POST /api/tickets` | 1 | unique title + `Idempotency-Key`, bypassing the 60 s idempotency window |

`seed_data.py` loads 20k rows: title prefix `PERF-`, ticket no `WO-SEED-%06d`, weighted status/priority/
category, `created_at` spread over 120 days. `cleanup_perf_data.py` deletes them by prefix afterwards.

## 3. First ladder: the knee is 200 users

Five steps 5 / 20 / 50 / 100 / 200, 2 minutes each, 30 s cooldown, ramp rate equal to the concurrency
(naive ramp — §6 explains why that is wrong).

| Users | Requests | RPS | p50 | p95 | p99 | Errors |
|---|---|---|---|---|---|---|
| 5 | 588 | 4.9 | 18 ms | 36 ms | 42 ms | 0.00% |
| 20 | 2339 | 19.5 | 22 ms | 51 ms | 69 ms | 0.00% |
| 50 | 5850 | 48.8 | 27 ms | 66 ms | 119 ms | 0.00% |
| 100 | 11606 | 96.1 | 35 ms | 84 ms | 149 ms | 0.00% |
| **200** | 16879 | **134.9** | **315 ms** | **946 ms** | 1407 ms | 0.00% |

100 → 200 users: throughput rises only 96 → 135 RPS (+40%) while p50 goes up 9× (35 → 315 ms). That is the
signature of queueing: **not one slow endpoint, every endpoint slower.** Even the cheapest call (detail,
8 ms) reaches 220 ms at 200 users. Uniform degradation points at a shared resource, not at a single query.

Login is the worst of the lot in that step: p50 3.6 s. That is 200 users hitting bcrypt in the same second
through `on_start` — a load-script start-up spike, not the steady state of the system under test. §5
removes it before measuring anything.

## 4. Locating it: the pool, not the database

At 200 users both sides were sampled simultaneously (`probe_app.py` reads actuator, `probe_mysql.py` reads
`SHOW GLOBAL STATUS`):

| Metric | Measured | Reading |
|---|---|---|
| `hikaricp.connections.active` | peak **10** | pinned at `maximum-pool-size=10` |
| `hikaricp.connections.pending` | mean 58 / peak **118** | 118 request threads queued for a connection |
| `hikaricp.connections.acquire` | **196 ms** mean | all of it spent queueing, none of it in SQL |
| MySQL `Threads_running` | mean 8.1 / peak 12 | on 12 logical cores the database is nowhere near busy |
| MySQL `Threads_connected` | peak 11 | 10 pool connections + 1 probe — **the app never used more than 10** |
| `Innodb_rows_read` | **2.22 M rows/s** | heavy read amplification, but MySQL keeps up (no CPU saturation, no slow-query pile-up) |

Four pieces of evidence, one conclusion: requests are stuck waiting for a connection, not in SQL and not in
MySQL compute.

One caveat on the numbers above: they come from the cold-start, all-users-in-one-second run, i.e. the worst
queueing of the day. Repeating 200 users after a warm-up drops `pending` to 31–67 (§5) — still queueing,
just less extreme. That is precisely why the re-measurement warms up and repeats.

Read amplification is worth recording on its own. `EXPLAIN` on 20k rows:

| Query | Plan | rows |
|---|---|---|
| Base list `ORDER BY created_at DESC LIMIT 20` | `idx_ticket_created`, backward index scan | 20 |
| Status-filtered list | `idx_ticket_status` + Using where | ≈69 |
| Keyword list | `idx_ticket_created` | 20 |
| **Keyword COUNT** | **`type=ALL`, full table scan** | **20008** |

Keyword search uses `LIKE '%kw%'`, so no index can help; the COUNT has to scan the table. That is why the
keyword task is intrinsically expensive and where most of the 2.22 M rows/s comes from. It was **not** fixed
here — a real fix means a full-text index or a search engine, a product-level decision — and is recorded as
load characterisation instead.

## 5. The change and the re-measurement

### Change 1: pool 10 → 30

`application.yml` already read `${DB_POOL_SIZE:10}`; the only edit was passing 30 at start-up. HikariCP's
rule of thumb (connections ≈ 2 × cores + effective spindles) puts a 6-core box at 12–24; 30 is a probe on
the generous side.

### Method: one variable, repeated, median

Why repeat at all: on this laptop a single 200-user p95 varies up to 3× (the pool-10 runs measured
277 / 663 / 319 ms). One run proves nothing. So the re-measurement uses a fixed procedure, three runs per
setting, medians:

1. Reset data to the same baseline: 20 000 perf rows, 20 008 rows total in the table for both groups.
2. Restart the backend (same code, same data), warm up 45 s (20 users, 5 users/s ramp), idle 10 s.
3. 200 users, 25 users/s ramp, 85 s, three times with 15 s idle between runs, actuator sampled throughout.

| Run | pool 10 RPS / p50 / p95 / p99 | pool 30 RPS / p50 / p95 / p99 |
|---|---|---|
| 1 | 170.0 / 105 / 277 / 421 ms | 187.7 / 31 / 61 / 167 ms |
| 2 | 149.0 / 199 / 663 / 1214 ms | 186.2 / 35 / 52 / 97 ms |
| 3 | 179.7 / 43 / 319 / 705 ms | 182.8 / 44 / 109 / 214 ms |
| **median** | **170.0 / 105 / 319 / 705 ms** | **186.2 / 35 / 61 / 167 ms** |
| `hikaricp.pending` peak | 31 / 67 / 34 | **0 / 0 / 0** |
| errors | 0.00% | 0.00% |

**p95 median 319 → 61 ms (−81%), p50 105 → 35 ms (−67%), throughput 170 → 186 RPS (+9.5%).**

The queueing itself says more than the percentiles:

- pool 10: `pending` peaks of 31 / 67 / 34, connection acquisition around 5.7 ms;
- pool 30: **no queueing at all** (peak 0), acquisition 0.05 ms.

Pool 10 also jitters far more (p95 277–663 ms, a 2.4× spread) while pool 30 stays at 52–109 ms:
**pool queueing amplifies host noise**, which is the practical argument for sizing the pool with headroom
rather than exactly to the measured need.

On the MySQL side `Threads_running` peaks at 11–14 across the same window — still inside 12 logical cores.
Raising the pool moved the bottleneck from "queueing" to "compute", not onto the database.

### Change 2: a write-path 500 — ticket numbers wrapping around

Once the pool stopped throttling, the next problem showed itself: `POST /api/tickets` started returning
**500 — 179 times (9.46%)** at 200 users.

Backend log: `Duplicate entry 'WO-20261201-0265' for key 'ticket.uk_ticket_no'`, on
`UPDATE ticket SET ticket_no=? WHERE id=?`.

The code (`TicketService#submit`):

```java
String ticketNo = "WO-" + now.format(TICKET_NO_DATE) + "-" + String.format("%04d", ticket.getId() % 10000);
```

The ticket number took `id % 10000`. On the 10 001st ticket of a day the sequence wraps to `0000` and
collides with an earlier ticket on the `uk_ticket_no` unique index — the endpoint returns 500. **It had
never surfaced before because the database had never seen 10 000 tickets in one day**; the load test
produced exactly that (the day's 10 000th ticket was created during the run, and the log filled with
duplicates).

This is a real product defect, not a test artifact: any tenant reaching ten thousand tickets a day breaks
from the 10 001st onward.

Fix: use the full auto-increment id, and let `%04d` widen as needed.

```java
String ticketNo = "WO-" + now.format(TICKET_NO_DATE) + "-" + String.format("%04d", ticket.getId());
```

Uniqueness now comes from the id itself: `id=10265` yields `WO-20261201-10265`, which no longer collides
with the `-0265` of `id=265`. A regression test (`submitKeepsTicketNoUniqueBeyondTenThousand`) asserts the
post-10 000 format; existing cases (id=100 → `-0100`) are unaffected and `TicketServiceTest` is green.

Re-measured at the same step after the fix: **0 create failures, 0.00% overall error rate.**

## 6. Ladder after the fix (fixed ramp)

With both changes in place the ladder ran again, the only procedural change being a 20 users/s ramp instead
of all-at-once and a 45 s warm-up before the first step (otherwise 200 bcrypt logins land in one second and
you measure the start-up spike).

| Users | Requests | RPS | p50 | p95 | p99 | Errors |
|---|---|---|---|---|---|---|
| 5 | 597 | 5.0 | 16 ms | 35 ms | 50 ms | 0.00% |
| 20 | 2363 | 19.7 | 16 ms | 24 ms | 37 ms | 0.00% |
| 50 | 5904 | 49.3 | 24 ms | 49 ms | 71 ms | 0.00% |
| 100 | 11611 | 96.2 | 22 ms | 41 ms | 56 ms | 0.00% |
| 200 | 19119 | 156.7 | 117 ms | 456 ms | 758 ms | 0.00% |

![Step-load ladder](docs/img/ladder.svg)

Up to 100 users the curve is flatter than before (p95 84 → 41 ms) with zero errors. The 200-user step still
lifts (456 ms), but be precise about what this curve is: **one JVM loaded continuously for ten minutes**, not
the restart-warm-up-85-second condition of the paired experiment. Under sustained load the JVM and the
generator compete for the same CPU, so 200 users reproduce poorly here (pool-30 medians were 61 / 52 / 109 ms
in the paired runs). Conclusions therefore rest on the repeated paired medians; the ladder is a trend line.

## 7. Limits

1. **One machine for everything.** locust, the JVM and MySQL share six cores; at 200 users the generator
   alone eats one. In a real deployment they separate and absolute numbers improve — but the mechanism
   (pool too small → queueing → p95 explodes) is machine-independent.
2. **Paired comparison only at the knee.** Change 1 was measured at 200 users only: that is the knee and the
   most expensive step. Below 100 users the pool never filled, so changing it should not matter — and it
   did not.
3. **Single-run numbers are not trustworthy.** The same configuration varies 2–3× in p95 across runs, so
   every claim is a three-run median. That is also why there is no "946 → 63 ms" cross-condition
   multiplication: across conditions this report states mechanism and order of magnitude, nothing more.
4. **Synthetic data and distribution.** 20k rows, 120 days, fixed weights. Real keyword hit rates and status
   distributions differ, so the true cost of that full-scan COUNT has to be recomputed on production-shaped
   data.
5. **No slow query log.** `SET GLOBAL slow_query_log` returns 1227 (the `kit` account has no SUPER), so the
   evidence chain runs on `EXPLAIN` + status deltas + actuator metrics and never leans on the slow log.
6. **Create is a write.** Every run writes real rows (~1500 per 85 s), so data is reset before each paired
   comparison; otherwise the two groups start with different row counts and the keyword COUNT cost drifts.

## 8. Three sentences for the interview

> Built a load-test baseline for a ticket system, stepping 5 → 200 users: at 200 the p95 jumps from 84 ms to
> 946 ms while throughput only gains 40%, and every endpoint degrades together — that means a shared resource.
> HikariCP metrics from actuator plus MySQL `Threads_running` pointed at a pool of 10: 118 threads queued for
> a connection at 196 ms each, while the database was using 8 of 12 cores.
> Raising the pool to 30 and repeating three times gave medians of p95 319 → 61 ms, p50 105 → 35 ms, +9.5%
> throughput and zero queueing — and the same runs exposed a ticket-number wrap-around that returned 500s,
> fixed with the full auto-increment id plus a regression test.
