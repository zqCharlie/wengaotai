# 回归全套：文档排版 + 界面几何 + 几何校验 + 文字口径 + 文种 + 硬编码闸门 + 全部 test_*.py。
# 任一项有差异时退出码 1。
#
# 质检 Q4 整改（迭代18）：
#   1) 解释器不再写死 $env:TEMP\pyrun\python.exe —— 依次取 -Python 参数 / GONGWEN_PY /
#      $env:TEMP\pyrun\python.exe / python，方便在任意机器与 CI 上跑。
#   2) 所有 test_*.py 自动发现并逐个执行，不再手工维护接入清单
#      （此前 29 个脚本只接了 11 个，剩下 18 个长期无人跑、慢慢烂掉）。
param([string]$Python = "")
$ErrorActionPreference = "Continue"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
$env:PYTHONIOENCODING = "utf-8"
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}

# ---- 解释器解析：显式参数 > 环境变量 > 旧的 TEMP 约定 > PATH 里的 python
$py = ""
if ($Python) { $py = $Python }
elseif ($env:GONGWEN_PY) { $py = $env:GONGWEN_PY }
else {
    $tmpPy = Join-Path $env:TEMP "pyrun\python.exe"
    if (Test-Path $tmpPy) { $py = $tmpPy } else { $py = "python" }
}
Write-Host "解释器：$py" -ForegroundColor DarkGray

$bad = 0
$step = 0
$total = 0          # 先数一遍，标题里写「n/总数」才有意义

# ---- 固定的「非 test_*.py」式检查：比较基线 / 几何快照 / 硬编码闸门 / 版本一致性
$fixed = @(
    @{ name = "文档排版回归";       file = "compare.py" },
    @{ name = "界面几何回归";       file = "ui_geometry.py" },
    @{ name = "界面硬编码闸门";     file = "style_lint.py" },
    @{ name = "版本号一致性";       file = "..\release\tools\check_versions.py" }
)
# ---- 自动发现：目录下所有 test_*.py
$tests = Get-ChildItem -Path $here -Filter "test_*.py" | Sort-Object Name | ForEach-Object { $_.Name }
$total = $fixed.Count + $tests.Count

function Invoke-Step($title, $file) {
    $script:step++
    Write-Host ""
    Write-Host ("================ {0}/{1} {2} ================" -f $script:step, $script:total, $title) -ForegroundColor Cyan
    & $script:py $file
    if ($LASTEXITCODE -ne 0) {
        Write-Host ("  ↑ {0} 未通过（退出码 {1}）" -f $file, $LASTEXITCODE) -ForegroundColor Red
        $script:bad = 1
    }
}

foreach ($f in $fixed) { Invoke-Step $f.name $f.file }

# REQ-21：几何检查再用打包后的 exe 走一遍——证明机器上没装 Python 也跑得起来
$exe = Join-Path (Split-Path -Parent $here) "文稿台.exe"
if (Test-Path $exe) {
    $exeSnap = Join-Path $env:TEMP "ui_geometry_by_exe.json"
    & $exe --ui-geometry --baseline (Join-Path $here "baseline\ui_geometry.json") -o $exeSnap 2>&1 |
        Select-Object -Last 1
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  exe 版几何检查没通过" -ForegroundColor Red
        $bad = 1
    } else {
        Write-Host "  exe 版几何检查通过（快照 $exeSnap）" -ForegroundColor Green
    }
} else {
    Write-Host "  没有 文稿台.exe，跳过 exe 版几何检查" -ForegroundColor Yellow
}

foreach ($t in $tests) { Invoke-Step $t $t }

Write-Host ""
if ($bad -ne 0) {
    Write-Host "发现差异，按上面的表逐条查（不要直接重建基线）。" -ForegroundColor Yellow
    exit 1
}
Write-Host ("全部通过（共 {0} 步）。" -f $total) -ForegroundColor Green
exit 0
