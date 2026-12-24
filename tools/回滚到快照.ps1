# 把 src\ 回滚到指定快照；回滚前会先把当前 src\ 存到 快照\<名称>-回滚前-<时间>\
# 用法： powershell -ExecutionPolicy Bypass -File 工具\回滚到快照.ps1 -Name "批次01-前"
param([Parameter(Mandatory = $true)][string]$Name)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$src = Join-Path $root "src"
$snap = Join-Path $root ("快照\" + $Name + "\src")
if (-not (Test-Path $snap)) {
    Write-Host "找不到快照：$Name" -ForegroundColor Red
    exit 1
}
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$safety = Join-Path $root ("快照\" + $Name + "-回滚前-" + $stamp + "\src")
New-Item -ItemType Directory -Force -Path $safety | Out-Null
Copy-Item -Path (Join-Path $src "*.py") -Destination $safety
Copy-Item -Path (Join-Path $src "*.ico") -Destination $safety -ErrorAction SilentlyContinue
Copy-Item -Path (Join-Path $src "*.png") -Destination $safety -ErrorAction SilentlyContinue
Copy-Item -Path (Join-Path $snap "*") -Destination $src -Force

# 快照里若同时存了规则与回归基线，一并还原，免得代码回滚了基线还是新的
$snapRules = Join-Path $root ("快照\" + $Name + "\规则")
if (Test-Path $snapRules) {
    $safetyRules = Join-Path $root ("快照\" + $Name + "-回滚前-" + $stamp + "\规则")
    New-Item -ItemType Directory -Force -Path $safetyRules | Out-Null
    Copy-Item -Path (Join-Path $root "规则\*.json") -Destination $safetyRules -ErrorAction SilentlyContinue
    Copy-Item -Path (Join-Path $snapRules "*") -Destination (Join-Path $root "规则") -Force
    Write-Host "规则也已回滚（原规则存到 $safetyRules）" -ForegroundColor Green
}
$snapBase = Join-Path $root ("快照\" + $Name + "\回归\baseline")
if (Test-Path $snapBase) {
    $base = Join-Path $root "回归\baseline"
    $safetyBase = Join-Path $root ("快照\" + $Name + "-回滚前-" + $stamp + "\回归\baseline")
    New-Item -ItemType Directory -Force -Path $safetyBase | Out-Null
    Copy-Item -Path (Join-Path $base "*") -Destination $safetyBase -Recurse -ErrorAction SilentlyContinue
    Copy-Item -Path (Join-Path $snapBase "*") -Destination $base -Recurse -Force
    Write-Host "回归基线也已回滚（原基线存到 $safetyBase）" -ForegroundColor Green
}
Write-Host "已回滚到 $Name；回滚前的 src 已存到 $safety" -ForegroundColor Green
Write-Host "下一步：cd 回归; python compare.py  应仍是 0 处差异" -ForegroundColor Cyan
