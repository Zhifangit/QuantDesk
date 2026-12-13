# QuantDesk 启动/停止脚本 v2
# 用法： start_quantdesk.ps1          启动（后台，等待 /healthz 就绪后打开浏览器）
#        start_quantdesk.ps1 -Stop    停止
# 注意：本文件必须保存为 UTF-8 with BOM，否则 Windows PowerShell 5.1 会乱码
param([switch]$Stop)

$ErrorActionPreference = 'Stop'
# 以脚本自身所在目录为基准，解压到任何路径都能用（不再写死 C:\QuantDesk）
$base = $PSScriptRoot
if (-not $base) { $base = Split-Path -Parent $MyInvocation.MyCommand.Path }
$port = 4917
$url  = "http://127.0.0.1:$port"

function Find-Python {
    $cands = @(
        $env:QUANTDESK_PYTHON,                          # 可选：环境变量指定解释器
        (Join-Path $base '.venv\Scripts\python.exe'),   # 可选：包内虚拟环境
        (Join-Path $base 'python.exe'),                 # 可选：包内便携版
        'C:\TradingAgentsCN\vendors\python\python.exe'  # 可选：本机便携版（不存在会自动跳过）
    )
    foreach ($c in $cands) { if ($c -and (Test-Path $c)) { return $c } }
    foreach ($n in @('python', 'python3', 'py')) {
        $cmd = Get-Command $n -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    return $null
}

function Get-QuantDeskProcs {
    Get-CimInstance Win32_Process -Filter "Name like '%python%'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*QuantDesk*app.py*' -or $_.CommandLine -like '*QuantDesk*run.py*' }
}

function Get-WatchdogProcs {
    Get-CimInstance Win32_Process -Filter "Name like '%python%'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*QuantDesk*watchdog.py*' }
}

# 看门狗保险（2026-12-10）：py_mini_racer 随机崩溃已出现两次，看门狗每2分钟查 healthz，挂了自动拉起
function Ensure-Watchdog {
    if (Get-WatchdogProcs) { return }
    $py = Find-Python
    if (-not $py) { return }
    $pyw = $py -replace 'python\.exe$', 'pythonw.exe'
    if (-not (Test-Path $pyw)) { $pyw = $py }
    Start-Process -FilePath $pyw -ArgumentList '-X', 'utf8', "$base\watchdog.py" -WorkingDirectory $base -WindowStyle Hidden
    Write-Host '[QuantDesk] 看门狗已启动（每2分钟检查，崩溃自动拉起）'
}

if ($Stop) {
    # 先停看门狗再停服务，防止停止过程中被自动复活
    foreach ($p in (Get-WatchdogProcs)) { Stop-Process -Id $p.ProcessId -Force; Write-Host "[QuantDesk] 看门狗已停止 PID $($p.ProcessId)" }
    $procs = Get-QuantDeskProcs
    if (-not $procs) { Write-Host '[QuantDesk] 未在运行'; exit 0 }
    foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force; Write-Host "[QuantDesk] 已停止 PID $($p.ProcessId)" }
    exit 0
}

if (Get-QuantDeskProcs) {
    Write-Host "[QuantDesk] 已在运行 → $url"
    Ensure-Watchdog
    Start-Process $url
    exit 0
}

$py = Find-Python
if (-not $py) {
    Write-Host '[QuantDesk] 找不到 Python，请安装 3.11 或修改脚本里的路径' -ForegroundColor Red
    exit 1
}
$pyw = $py -replace 'python\.exe$', 'pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = $py }

Write-Host "[QuantDesk] Python: $py"
Write-Host "[QuantDesk] 启动服务（后台）..."
Set-Location $base
$env:PYTHONIOENCODING = 'utf-8'
$env:QUANTDESK_HOST = '127.0.0.1'
$env:QUANTDESK_PORT = "$port"
Start-Process -FilePath $pyw -ArgumentList '-X', 'utf8', "$base\app.py" `
    -WorkingDirectory $base -WindowStyle Hidden `
    -RedirectStandardOutput "$base\data\stdout.log" -RedirectStandardError "$base\data\stderr.log"
Ensure-Watchdog

Write-Host -NoNewline '[QuantDesk] 等待 /healthz'
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 1500
    Write-Host -NoNewline '.'
    try {
        $r = Invoke-RestMethod "$url/healthz" -TimeoutSec 3
        if ($r.ok -or $r.db) { $ok = $true; break }
    } catch { }
}
Write-Host ''
if ($ok) {
    Write-Host "[QuantDesk] 就绪 → $url" -ForegroundColor Green
    Write-Host "[QuantDesk] 日志: data\quantdesk.log   （不再只看 stdout.log）"
} else {
    Write-Host "[QuantDesk] 启动失败或超时，请查看 data\stderr.log" -ForegroundColor Red
    exit 1
}
Start-Process $url
