# QuantDesk 启动/停止脚本 v2
# 用法： start_quantdesk.ps1          启动（后台，等待 /healthz 就绪后打开浏览器）
#        start_quantdesk.ps1 -Stop    停止
# 注意：本文件必须保存为 UTF-8 with BOM，否则 Windows PowerShell 5.1 会乱码
param([switch]$Stop)

$ErrorActionPreference = 'Stop'
$base = 'C:\QuantDesk'
$port = 4917
$url  = "http://127.0.0.1:$port"

function Find-Python {
    $cands = @(
        'C:\TradingAgentsCN\vendors\python\python.exe',
        'C:\QuantDesk\.venv\Scripts\python.exe',
        (Join-Path $base 'python.exe')
    )
    foreach ($c in $cands) { if (Test-Path $c) { return $c } }
    foreach ($n in @('python', 'py')) {
        $cmd = Get-Command $n -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    return $null
}

function Get-QuantDeskProcs {
    Get-CimInstance Win32_Process -Filter "Name like '%python%'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*QuantDesk*app.py*' -or $_.CommandLine -like '*QuantDesk*run.py*' }
}

if ($Stop) {
    $procs = Get-QuantDeskProcs
    if (-not $procs) { Write-Host '[QuantDesk] 未在运行'; exit 0 }
    foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force; Write-Host "[QuantDesk] 已停止 PID $($p.ProcessId)" }
    exit 0
}

if (Get-QuantDeskProcs) {
    Write-Host "[QuantDesk] 已在运行 → $url"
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
