# perf-test-kit

**English** | [中文](README.zh-CN.md)

[![perf-smoke](https://github.com/123chenyunzhu/perf-test-kit/actions/workflows/perf-smoke.yml/badge.svg)](https://github.com/123chenyunzhu/perf-test-kit/actions/workflows/perf-smoke.yml)

A local load-testing kit for the `workorder-platform` backend (Spring Boot 3.5 + MyBatis-Plus + MySQL):
step-load to find the knee, sample app and database metrics in parallel to prove where the bottleneck is,
then re-measure at the same load steps to verify the fix.

Single machine, 200 concurrent users max, never pointed at anything but localhost.

## Key results

![Paired re-measurement at 200 concurrent users](docs/img/paired-200.svg)

| | pool 10 (default) | pool 30 | change |
|---|---|---|---|
| Throughput (median) | 170.0 RPS | 186.2 RPS | +9.5% |
| p50 (median) | 105 ms | 35 ms | −67% |
| p95 (median) | 319 ms | 61 ms | **−81%** |
| p99 (median) | 705 ms | 167 ms | −76% |
| HikariCP `pending` peak | 31 / 67 / 34 | **0 / 0 / 0** | queueing gone |

At 200 concurrent users 3×3 paired runs, after 45 s warm-up. MySQL `Threads_running` stayed at 11–14
on a 12-thread box throughout — the bottleneck was pool queueing, not database compute.

The kit also surfaced a real product defect: ticket numbers were built as `id % 10000`, so the 10,001st
ticket of a day wrapped around and collided with `uk_ticket_no` — 179 HTTP 500s (9.46%) at 200 users.
Fixed upstream (full auto-increment id) plus a regression test.

Full write-up: [perf-report.md](perf-report.md) · 中文版: [perf-report.zh-CN.md](perf-report.zh-CN.md).
Both charts are generated from the raw CSVs by `make_charts.py` — no numbers are typed in by hand.

## 0. Install

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`requirements.txt` pins the load generator, the MySQL driver and pytest; `make_charts.py` is stdlib-only
on purpose, so charts need no plotting dependency.


## 1. Environment

| Component | Notes |
|---|---|
| System under test | `workorder-platform/backend`, `mvn spring-boot:run`, port 8080 |
| MySQL | 8.4 @ 127.0.0.1:3307, database `workorder`, account `kit/kit1234` |
| Load generator | this repo's own venv (locust 2.47.0 + pymysql) |

Start the backend — pool size and metrics endpoints are env vars, no code changes:

```powershell
$env:DB_URL='jdbc:mysql://127.0.0.1:3307/workorder?useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=UTC&characterEncoding=UTF-8'
$env:DB_USERNAME='kit'; $env:DB_PASSWORD='kit1234'
$env:JWT_SECRET='local-dev-secret-change-me-please-0123456789'
$env:DB_POOL_SIZE='30'                                                   # HikariCP max, default 10
$env:MANAGEMENT_ENDPOINTS_WEB_EXPOSURE_INCLUDE='health,info,metrics'     # required to scrape Hikari metrics
$env:SPRING_FLYWAY_VALIDATE_ON_MIGRATE='false'                           # see pitfall 1
cd workorder-platform\backend; mvn -q spring-boot:run
```

## 2. Seed data

```powershell
# wipe the previous run's rows, then load 20k tickets (title prefix PERF-, ticket no WO-SEED-%06d)
python seed_data.py --count 20000
# wipe only
python seed_data.py --clean
```

Why seed at all: on an empty table the queries never touch an index or the clustered index, so you end up
measuring network round-trips instead of database cost. 20k tickets spread over 120 days, 4 requesters
and 5 statuses gives LIST / keyword / COUNT their real weight.

## 3. Run the ladder

```powershell
.\.venv\Scripts\python.exe run_ladder.py --label before --ramp 20 --warmup 45
```

Five fixed steps 5 / 20 / 50 / 100 / 200, 2 minutes each, 30 s cooldown between steps. Results land in
`results\<timestamp>-<label>\` with `uN_stats.csv`, `uN_failures.csv`, `uN_stats_history.csv` and a copy of
the locustfile used, so every number is traceable.

Two flags matter — do not use the default "all users in one second":

- `--ramp`: users per second. `-r <concurrency>` spawns everything in one second, so 200 `on_start` logins
  (bcrypt, ~100 ms CPU each) hit at once and you measure the startup spike, not steady state.
- `--warmup`: run 20 users for 45 s before the first step. Without it, step 1 is mostly JIT compilation.

## 4. Read the results

```powershell
.\.venv\Scripts\python.exe analyze.py results\20261201-112659-before
.\.venv\Scripts\python.exe summarize_dir.py results\ab3-pool30   # median across repeated runs
```

`analyze.py` prints RPS / weighted p50 / p95 / p99 / error rate per step and reports the knee as the first
step with p95 > 200 ms or error rate > 1%. `summarize_dir.py` takes the median across repeats — on this
laptop a single 200-user p95 can vary 2–3×, so **single runs are not trustworthy**.

## 5. Evidence: where is the bottleneck really

Sample both sides while the load runs:

```powershell
# application side: pool queue depth, connections in use, acquisition time, in-flight requests
.\.venv\Scripts\python.exe probe_app.py --seconds 95 --csv results\probe_app.csv
# database side: Threads_running, QPS, Innodb_rows_read delta
.\.venv\Scripts\python.exe probe_mysql.py --seconds 95 --csv results\probe_mysql.csv
```

Reading it: `hikaricp.connections.active` pinned at the pool ceiling with `pending` persistently > 0,
while MySQL `Threads_running` sits far below core count — the bottleneck is pool queueing, not database
compute. The opposite pattern means the database is the problem.

## 5b. Before/after, one variable at a time

```powershell
.\.venv\Scripts\python.exe reset_baseline.py          # reset data to a fixed 20k-row baseline
pwsh -File .\restart_backend.ps1 -PoolSize 30        # restart backend with a given pool size (GC log on)
# warm up 45 s → 200 users for 85 s × 3 runs → median
```

`restart_backend.ps1` kills the old backend, sets the env vars and waits until `/actuator/health` is UP.

## 6. Load model

Five tasks in `locustfile.py`, weights 4:3:2:1:1:

| Task | Request | Weight |
|---|---|---|
| Default page | `GET /api/tickets?page=N&size=20` | 4 |
| Status filter | `GET /api/tickets?status=...` | 3 |
| Keyword search | `GET /api/tickets?keyword=打印机` (~1/8 of rows hit) | 2 |
| Detail | `GET /api/tickets/{id}` (300 real ids sampled at start) | 1 |
| Create | `POST /api/tickets` (unique title + `Idempotency-Key`) | 1 |

Think time 0.5–1.5 s; `on_start` logs in once per user (that login is itself a request, and bcrypt at
~100 ms inflates p99 at the 5-user step).

## 7. Known pitfalls

1. **Flyway validation fails on startup**: `V3__ticket_idempotency.sql` was edited after it had been applied,
   so the checksum no longer matches and the app exits with `Validate failed`. Worked around with
   `SPRING_FLYWAY_VALIDATE_ON_MIGRATE=false`; schema is left untouched (applied migrations never re-run).
   Proper fix: restore the applied script and put the change in a new V4.
2. **`mysql.exe` argument parsing**: `mysql.exe -h127.0.0.1` gets mangled by PowerShell and prints help.
   Everything here goes through pymysql instead.
3. **Slow query log unavailable**: `SET GLOBAL slow_query_log` returns 1227 — the `kit` account has no SUPER.
   Evidence comes from `SHOW GLOBAL STATUS` deltas + `EXPLAIN` + actuator metrics instead.
4. **Everything on one box**: locust, the JVM and MySQL share a 6-core/12-thread laptop, so absolute numbers
   at 200 users are not a real server's numbers. Conclusions rest on same-machine before/after comparisons.

## 8. Layout

```
seed_data.py          seed / clean the dataset
locustfile.py         the load script
run_ladder.py         step-load driver (ramp rate and warm-up configurable)
analyze.py            CSV → markdown summary + knee detection (pure logic, unit-tested)
summarize_dir.py      repeated runs → median
probe_app.py          app-side sampling (actuator: Hikari pending/active/acquire)
probe_mysql.py        db-side sampling (Threads_running, QPS, rows_read delta)
restart_backend.ps1   restart the system under test with a given pool size (GC log)
reset_baseline.py     reset data to a fixed baseline so runs are comparable
cleanup_perf_data.py  delete perf data by title prefix
ci_check.py           threshold gate for CI (p95 / error rate / min RPS, unit-tested)
make_charts.py        raw CSV → docs/img/*.svg (stdlib only, no plotting dependency)
tests/                pytest for the kit's own rules
perf-report.md        the report: knee, evidence, change, re-measurement, limits
perf-report.zh-CN.md  the same report in Chinese
results/              raw CSV per run (directory name carries timestamp + label)
docs/img/             the two charts, regenerated from results/ by make_charts.py
requirements.txt      locust / pymysql / pytest pins
```

## 8b. Tests for the kit itself

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

15 cases covering the two rules this kit is judged on: how per-endpoint rows are weighted into one number,
and where the knee is declared (`p95 > 200 ms` or `error rate > 1%`, first breaching step only —
a single slow endpoint must not move a step whose weighted p95 is fine). No database, no load: 0.1 s.

`ci_check.py` is tested the same way, including its exit codes (0 pass / 1 breach / 2 missing file) and the
inclusive boundary (a run exactly at the threshold passes).

## 9. CI smoke

`.github/workflows/perf-smoke.yml` — runs on push to main, nightly at 19:00 UTC, and on demand.
A `concurrency` group cancels superseded runs of the same branch, and the Maven build retries 3× because
Maven Central answers 429 under parallel runs.

Two jobs:

- **unit** — `pytest tests -q`. Seconds, no services.
- **smoke** — boots a `mysql:8.4` service (3306, database `workorder`, `kit/kit1234`), clones
  `workorder-platform` and packages it, starts the backend and polls `/actuator/health`, seeds 20k rows,
  runs locust with 10 users for 60 s, gates on `ci_check.py`, and uploads `ci/` as an artifact either way.

Thresholds: error rate ≤ 1%, p95 ≤ 500 ms (10 users against pool 30 measures 30–40 ms locally, so the gate
is 10× loose — it only catches real regressions).

DB connection parameters (`DB_HOST` / `DB_PORT` / `DB_NAME`) are env-driven; local default stays 3307, CI
points them at the service on 3306. CI does not run the ladder or A/B comparisons — those need the machine
to themselves and stay local.

A green run: 582 requests, 0 errors, p95 34 ms. The two jobs take about 2.5 minutes when Maven Central
behaves; with 429 retries the record so far is 9 minutes.
