# perf-test-kit

[English](README.md) | **中文**

针对 `workorder-platform` 后端（Spring Boot 3.5 + MyBatis-Plus + MySQL）的本地性能测试套件：
阶梯加压定位拐点、并行采应用与数据库指标定位瓶颈、同档位复测验证优化效果。

单机跑，200 并发封顶，不压线上环境。

## 一、环境

| 组件 | 说明 |
|---|---|
| 被测后端 | `D:\code\workorder-platform\backend`，`mvn spring-boot:run`，端口 8080 |
| MySQL | 8.4.5 @ 127.0.0.1:3307，库 `workorder`，账号 `kit/kit1234` |
| 压测端 | 本套件独立 venv（locust 2.47.0 + pymysql） |

起后端（连接池大小、指标端点都走环境变量，改行为不改代码）：

```powershell
$env:DB_URL='jdbc:mysql://127.0.0.1:3307/workorder?useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=UTC&characterEncoding=UTF-8'
$env:DB_USERNAME='kit'; $env:DB_PASSWORD='kit1234'
$env:JWT_SECRET='local-dev-secret-change-me-please-0123456789'
$env:DB_POOL_SIZE='30'                                                   # HikariCP 上限，默认 10
$env:MANAGEMENT_ENDPOINTS_WEB_EXPOSURE_INCLUDE='health,info,metrics'     # 采 Hikari 指标要放开
$env:SPRING_FLYWAY_VALIDATE_ON_MIGRATE='false'                           # 见「已知坑」第 1 条
cd D:\code\workorder-platform\backend; mvn -q spring-boot:run
```

## 二、灌数据

```powershell
# 先清掉上次的压测数据，再灌 2 万条（标题前缀 PERF-，单号 WO-SEED-%06d）
D:\code\api-test-kit\.venv\Scripts\python.exe seed_data.py --count 20000
# 只清不灌
D:\code\api-test-kit\.venv\Scripts\python.exe seed_data.py --clean
```

灌数用 api-test-kit 的解释器是因为它装了 pymysql；本套件 venv 也有，二选一都行。

## 三、跑阶梯

```powershell
.\.venv\Scripts\python.exe run_ladder.py --label before --ramp 20 --warmup 45
```

固定 5 / 20 / 50 / 100 / 200 五档，每档 2 分钟，档间冷却 30 秒；结果落 `results\<时间戳>-<label>\`，
含每档 `uN_stats.csv`、`uN_failures.csv`、`uN_stats_history.csv`，以及当次用的 locustfile 副本（保证可追溯）。

两个参数很关键，别用默认的「1 秒起满」：

- `--ramp`：爬坡速率（用户/秒）。用 `-r <并发数>` 会在 1 秒内起满，200 个 `on_start` 登录（bcrypt，约 100 ms CPU）
  一起砸上来，测到的是启动冲击，不是稳态。
- `--warmup`：首档前先用 20 用户跑 45 s 预热，否则第一档的数字全是 JIT 编译开销。

## 四、看结果

```powershell
.\.venv\Scripts\python.exe analyze.py results\20261201-112659-before
.\.venv\Scripts\python.exe summarize_dir.py results\ab3-pool30   # 同配置重复跑 n 次时看中位数
```

`analyze.py` 输出每档的 RPS / 加权 p50 / p95 / p99 / 错误率，并按「p95 > 200 ms 或错误率 > 1% 的第一档」判定拐点。
`summarize_dir.py` 用来把重复实验的中位数算出来——这台机器单次 200 并发的 p95 能差 2–3 倍，**单次数字不可信**。

## 五、取证（瓶颈到底在哪）

压测同时另开窗口采两侧指标：

```powershell
# 应用侧：连接池排队数、连接占用、取连接耗时、在途请求
.\.venv\Scripts\python.exe probe_app.py --seconds 95 --csv results\probe_app.csv
# 数据库侧：Threads_running、QPS、Innodb_rows_read 增量
.\.venv\Scripts\python.exe probe_mysql.py --seconds 95 --csv results\probe_mysql.csv
```

判读：`hikaricp.connections.active` 贴住池上限、`pending` 持续 > 0，同时 MySQL `Threads_running`
远低于核数 —— 瓶颈在连接池排队，不在数据库算力。反过来则是库的问题。

## 五之二、改动前后怎么比

只改一个变量，其余条件复现：

```powershell
.\.venv\Scripts\python.exe reset_baseline.py          # 数据擦到 20000 条固定基线
pwsh -File .\restart_backend.ps1 -PoolSize 30        # 按指定池大小重启后端（含 GC 日志）
# 预热 45 s → 200 并发 85 s × 3 次，取中位数
```

`restart_backend.ps1` 会杀掉旧后端、带好一半环境变量、等 `/actuator/health` 变 UP 才返回。
池大小、指标端点、Flyway 校验开关都走环境变量，改行为不改代码。

## 六、负载模型

`locustfile.py` 里 5 个 task，权重 4:3:2:1:1：

| task | 请求 | 权重 |
|---|---|---|
| 默认分页 | `GET /api/tickets?page=N&size=20` | 4 |
| 状态过滤 | `GET /api/tickets?status=...` | 3 |
| 关键字 | `GET /api/tickets?keyword=打印机`（约命中存量 1/8） | 2 |
| 详情 | `GET /api/tickets/{id}`（启动时从库里随机取 300 个真实 id） | 1 |
| 建单 | `POST /api/tickets`（唯一标题 + `Idempotency-Key`） | 1 |

思考时间 0.5–1.5 s；`on_start` 登录一次拿 token（登录本身算 1 次请求，bcrypt 约 100 ms，会拉高 5 并发档的 p99）。

## 七、已知坑

1. **Flyway 校验失败起不来**：`V3__ticket_idempotency.sql` 在已应用到库之后被改过，checksum 对不上，
   启动直接 `Validate failed`。压测期间用 `SPRING_FLYWAY_VALIDATE_ON_MIGRATE=false` 绕过，
   库里表结构保持原样（已应用的迁移不会重跑）。治本做法是恢复已应用脚本、把改动放进新的 V4。
2. **mysql.exe 传参**：`mysql.exe -h127.0.0.1` 会被 PowerShell 拆坏并打印 help；本套件一律走 pymysql。
3. **慢查询日志开不了**：`SET GLOBAL slow_query_log` 报 1227，`kit` 账号没有 SUPER，取证改用
   `SHOW GLOBAL STATUS` 增量 + `EXPLAIN` + actuator 指标。
4. **单机同压**：locust、JVM、MySQL 抢同一台 6 核 12 线程的机器，200 并发档的绝对值不完全等于
   真实服务器表现，结论以「同机同条件下的前后对比」为准。

## 八、目录

```
seed_data.py          灌数/清理
locustfile.py         负载脚本
run_ladder.py         阶梯驱动（爬坡速率、预热可配）
analyze.py            CSV → markdown 汇总 + 拐点判定
summarize_dir.py      多次重复实验 → 中位数
probe_app.py          应用侧指标采样（actuator：Hikari 排队/占用/取连接耗时）
probe_mysql.py        数据库侧指标采样（Threads_running、QPS、rows_read 增量）
restart_backend.ps1   按指定连接池大小重启被测后端（带 GC 日志）
reset_baseline.py     数据擦到固定基线，保证前后两轮存量一致
cleanup_perf_data.py  按前缀删压测数据
perf-report.md        报告：拐点、证据、改动、复测、局限
results/              每次运行的原始 CSV（目录名带时间戳与 label）
```

## 九、CI 冒烟

`.github/workflows/perf-smoke.yml`：push 到 main、每晚 03:00（北京）、手动触发，跑一遍固定小负载防回归。

做的事：起 `mysql:8.4` service（3306，库 `workorder`，账号 `kit/kit1234`）→ clone `workorder-platform`
并 `mvn -DskipTests package` → 起后端并轮询 `/actuator/health` → `seed_data.py --count 20000` →
locust 10 用户 60 秒 → `ci_check.py` 卡阈值 → 无论成败都上传 `ci/` 产物。

阈值：错误率 ≤ 1%、p95 ≤ 500 ms（本地池 30 时 10 并发 p95 约 30–40 ms，留了十倍余量，只拦明显劣化）。

数据库连接参数（`DB_HOST`/`DB_PORT`/`DB_NAME`）已从写死改成读环境变量，本地默认仍是 3307，
CI 里指向 service 的 3306。CI 不跑阶梯、不做前后对比——那套要独占机器，留给本地。

最近一次绿色运行：`ci_check` 通过，聚合 582 请求 / 0 错误 / p95 34 ms，整条流水线约 9 分钟。
