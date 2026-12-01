# perf-test-kit

[English](README.md) | **中文**

[![perf-smoke](https://github.com/123chenyunzhu/perf-test-kit/actions/workflows/perf-smoke.yml/badge.svg)](https://github.com/123chenyunzhu/perf-test-kit/actions/workflows/perf-smoke.yml)

针对 `workorder-platform` 后端（Spring Boot 3.5 + MyBatis-Plus + MySQL）的本地性能测试套件：
阶梯加压定位拐点、并行采应用与数据库指标定位瓶颈、同档位复测验证优化效果。

单机跑，200 并发封顶，不压线上环境。

## 关键结果

![200 并发的配对复测](docs/img/paired-200.svg)

| | 池 10（默认） | 池 30 | 变化 |
|---|---|---|---|
| 吞吐（中位数） | 170.0 RPS | 186.2 RPS | +9.5% |
| p50（中位数） | 105 ms | 35 ms | −67% |
| p95（中位数） | 319 ms | 61 ms | **−81%** |
| p99（中位数） | 705 ms | 167 ms | −76% |
| `hikaricp.pending` 峰值 | 31 / 67 / 34 | **0 / 0 / 0** | 排队消失 |

200 并发、每组三次配对实验、预热 45 s。同期 MySQL `Threads_running` 峰值 11–14，12 线程的机器没跑满——
瓶颈是连接池排队，不是数据库算力。

另外还压出一个真缺陷：单号取 `id % 10000`，当天第 10001 单会回绕撞唯一索引，200 并发下建单返 500 共
179 次（9.46%）。已在被测仓库修复（改用完整自增 id）并补回归用例。

完整报告：[perf-report.md](perf-report.md) · 中文：[perf-report.zh-CN.md](perf-report.zh-CN.md)。
两张图都由 `make_charts.py` 从原始 CSV 生成，报告里的数字没有一个是手敲的。

## 〇、装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`requirements.txt` 锁 locust / pymysql / pytest；`make_charts.py` 只用标准库，所以画图不需要额外的绘图依赖。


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
analyze.py            CSV → markdown 汇总 + 拐点判定（纯函数，有单测）
summarize_dir.py      多次重复实验 → 中位数
probe_app.py          应用侧指标采样（actuator：Hikari 排队/占用/取连接耗时）
probe_mysql.py        数据库侧指标采样（Threads_running、QPS、rows_read 增量）
restart_backend.ps1   按指定连接池大小重启被测后端（带 GC 日志）
reset_baseline.py     数据擦到固定基线，保证前后两轮存量一致
cleanup_perf_data.py  按前缀删压测数据
ci_check.py           CI 阈值卡口（p95 / 错误率 / RPS 下限，有单测）
make_charts.py        原始 CSV → docs/img/*.svg（只用标准库，不挂绘图依赖）
tests/                套件自身规则的 pytest 用例
perf-report.md        报告（英文）：拐点、证据、改动、复测、局限
perf-report.zh-CN.md  同一份报告的中文版
results/              每次运行的原始 CSV（目录名带时间戳与 label）
docs/img/            两张图，由 make_charts.py 从 results/ 重算生成
requirements.txt      locust / pymysql / pytest 的版本锁
```

## 八之二、套件自己的测试

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

15 条用例，只测这套件真正会被人追问的两条规则：各接口怎么加权成一个数、拐点在哪一档判。
判据是「首个 p95 > 200 ms 或错误率 > 1% 的档位」，并且**单个慢接口不能把加权 p95 还正常的档位判成拐点**。
不连库、不加压，0.1 秒跑完。

`ci_check.py` 同样有用例，含三个退出码（0 通过 / 1 越界 / 2 没有结果文件）和边界（正好等于阈值算通过）。

## 九、CI 冒烟

`.github/workflows/perf-smoke.yml`：push 到 main、每晚 03:00（北京）、手动触发。
带 `concurrency` 组（同分支新提交会取消上一次），Maven 构建失败重试三次——并发跑时 Maven Central 会返 429。

两个 job：

- **unit**：`pytest tests -q`，几秒钟，不起任何服务；
- **smoke**：起 `mysql:8.4` service（3306，库 `workorder`，账号 `kit/kit1234`）→ clone `workorder-platform`
  并 `mvn -DskipTests package` → 起后端并轮询 `/actuator/health` → `seed_data.py --count 20000` →
  locust 10 用户 60 秒 → `ci_check.py` 卡阈值 → 无论成败都上传 `ci/` 产物。

阈值：错误率 ≤ 1%、p95 ≤ 500 ms（本地池 30 时 10 并发 p95 约 30–40 ms，留了十倍余量，只拦明显劣化）。

数据库连接参数（`DB_HOST`/`DB_PORT`/`DB_NAME`）已从写死改成读环境变量，本地默认仍是 3307，
CI 里指向 service 的 3306。CI 不跑阶梯、不做前后对比——那套要独占机器，留给本地。

一次绿色运行：`ci_check` 通过，聚合 582 请求 / 0 错误 / p95 34 ms。Maven Central 正常时两个 job 合计约 2.5 分钟，
遇到 429 重试那几次最长 9 分钟。
