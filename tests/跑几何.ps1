# 一键跑界面几何回归（REQ-21）
#   优先用打包好的 文稿台.exe，机器上没装 Python 也能跑；
#   没有 exe 时退回源码入口 ui_geometry.py。
# 用法：
#   pwsh -NoProfile -File tests\跑几何.ps1                  # 与基线比，有差异退出码 1
#   pwsh -NoProfile -File tests\跑几何.ps1 -ForceBaseline    # 重建基线（需明确同意）
$ErrorActionPreference = "Continue"
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$env:PYTHONIOENCODING = "utf-8"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
$exe = Join-Path $root "文稿台.exe"
$base = Join-Path $here "baseline\ui_geometry.json"
$outDir = Join-Path $here "结果"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$snap = Join-Path $outDir "ui_geometry-$stamp.json"
$logFile = Join-Path $outDir "几何-$stamp.log"

$argvList = @("--ui-geometry", "--baseline", $base, "-o", $snap)
if ($args -contains "-ForceBaseline") { $argvList += "--force-baseline" }

if (Test-Path $exe) {
    Write-Host "用 exe 跑：$exe" -ForegroundColor Cyan
    & $exe @argvList 2>&1 | Tee-Object -FilePath $logFile
} else {
    $py = Join-Path $env:TEMP "pyrun\python.exe"
    if (-not (Test-Path $py)) { $py = "python" }
    Write-Host "没有 exe，退回源码：$py" -ForegroundColor Yellow
    & $py (Join-Path $here "ui_geometry.py") @argvList 2>&1 | Tee-Object -FilePath $logFile
}
$code = $LASTEXITCODE
Write-Host ""
Write-Host "几何快照：$snap"
Write-Host "运行日志：$logFile"
if ($code -ne 0) { Write-Host "结果：有几何差异（退出码 $code）" -ForegroundColor Red }
else { Write-Host "结果：通过" -ForegroundColor Green }
exit $code
