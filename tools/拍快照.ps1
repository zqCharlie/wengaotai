# 给 src\ 拍一份快照，作为本批改动的回滚点。
# 用法： powershell -ExecutionPolicy Bypass -File 工具\拍快照.ps1 -Name "批次01-前"
param([Parameter(Mandatory = $true)][string]$Name)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$src = Join-Path $root "src"
$dst = Join-Path $root ("快照\" + $Name + "\src")
if (Test-Path (Join-Path $root ("快照\" + $Name))) {
    Write-Host "快照已存在：$Name（不覆盖，换个名字）" -ForegroundColor Yellow
    exit 1
}
New-Item -ItemType Directory -Force -Path $dst | Out-Null
Copy-Item -Path (Join-Path $src "*.py") -Destination $dst
Copy-Item -Path (Join-Path $src "*.ico") -Destination $dst -ErrorAction SilentlyContinue
Copy-Item -Path (Join-Path $src "*.png") -Destination $dst -ErrorAction SilentlyContinue
$manifest = Join-Path $root ("快照\" + $Name + "\sha256.txt")

# 规则文件与回归基线一起存：批次 09 重建基线后才发现，只存 src 会导致
# 「代码回滚了、基线还是新的」，compare.py 立刻一片红。
$rules = Join-Path $root "规则"
$dstRules = Join-Path $root ("快照\" + $Name + "\规则")
if (Test-Path $rules) {
    New-Item -ItemType Directory -Force -Path $dstRules | Out-Null
    Copy-Item -Path (Join-Path $rules "*.json") -Destination $dstRules
}
$base = Join-Path $root "回归\baseline"
$dstBase = Join-Path $root ("快照\" + $Name + "\回归\baseline")
if (Test-Path $base) {
    New-Item -ItemType Directory -Force -Path $dstBase | Out-Null
    Copy-Item -Path (Join-Path $base "*") -Destination $dstBase -Recurse
}

Get-ChildItem $dst -File | Get-FileHash -Algorithm SHA256 |
    ForEach-Object { "{0}  {1}" -f $_.Hash, (Split-Path -Leaf $_.Path) } |
    Set-Content -LiteralPath $manifest -Encoding utf8
$note = Join-Path $root ("快照\" + $Name + "\说明.txt")
"名称：$Name`r`n时间：$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')`r`n内容：src\ 的 .py/.ico/.png；规则\*.json；回归\baseline\`r`n回滚：powershell -File 工具\回滚到快照.ps1 -Name `"$Name`"" |
    Set-Content -LiteralPath $note -Encoding utf8
Write-Host "已拍快照：$dst" -ForegroundColor Green
Write-Host "回滚：powershell -ExecutionPolicy Bypass -File 工具\回滚到快照.ps1 -Name `"$Name`"" -ForegroundColor Cyan
