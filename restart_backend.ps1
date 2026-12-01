param([int]$PoolSize = 10)
# 按指定连接池大小重启被测后端，并等到 /actuator/health 为 UP。
# 用法：pwsh -File restart_backend.ps1 -PoolSize 30

$ErrorActionPreference = 'Stop'

Get-CimInstance Win32_Process -Filter "Name='java.exe'" |
    Where-Object { $_.CommandLine -match 'spring-boot|maven' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 3

$env:DB_URL = 'jdbc:mysql://127.0.0.1:3307/workorder?useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=UTC&characterEncoding=UTF-8'
$env:DB_USERNAME = 'kit'
$env:DB_PASSWORD = 'kit1234'
$env:JWT_SECRET = 'local-dev-secret-change-me-please-0123456789'
$env:MANAGEMENT_ENDPOINTS_WEB_EXPOSURE_INCLUDE = 'health,info,metrics'
$env:SPRING_FLYWAY_VALIDATE_ON_MIGRATE = 'false'
$env:DB_POOL_SIZE = "$PoolSize"

$log = "D:\code\perf-test-kit\results\backend-pool$PoolSize.log"
$gcLog = "D:\code\perf-test-kit\results\gc.log"
Set-Location D:\code\workorder-platform\backend
# 打开 GC 日志：长会话里 p95 会漂，需要看清是不是 GC 造成的
Start-Process -FilePath 'D:\env\maven\bin\mvn.cmd' `
    -ArgumentList '-q', 'spring-boot:run', "-Dspring-boot.run.jvmArguments=-Xlog:gc:file=$gcLog" `
    -RedirectStandardOutput $log -RedirectStandardError "$log.err" -NoNewWindow | Out-Null

for ($i = 0; $i -lt 40; $i++) {
    try {
        $health = Invoke-RestMethod http://127.0.0.1:8080/actuator/health -TimeoutSec 3
        if ($health.status -eq 'UP') {
            $max = (Invoke-RestMethod http://127.0.0.1:8080/actuator/metrics/hikaricp.connections.max -TimeoutSec 3).measurements[0].value
            "后端已就绪，HikariCP maximumPoolSize=$max"
            exit 0
        }
    } catch { Start-Sleep -Seconds 4 }
}
"后端 150 秒内没起来，看 $log" | Write-Error
exit 1
