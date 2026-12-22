# 回归全套：文档排版 + 界面几何 + 几何校验 + 文字口径 + 文种 + 硬编码闸门。任一项有差异时退出码 1。
$ErrorActionPreference = "Continue"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
$env:PYTHONIOENCODING = "utf-8"
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$py = Join-Path $env:TEMP "pyrun\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host "================ 1/13 文档排版回归 ================" -ForegroundColor Cyan
& $py "compare.py"
$bad = $LASTEXITCODE

Write-Host ""
Write-Host "================ 2/13 界面几何回归 ================" -ForegroundColor Cyan
& $py "ui_geometry.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }
# REQ-21：同一条检查再用打包后的 exe 走一遍——证明机器上没装 Python 也跑得起来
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

Write-Host ""
Write-Host "================ 3/13 几何校验（量 PDF 版心） ================" -ForegroundColor Cyan
& $py "test_geom.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 4/13 文字口径校验 ================" -ForegroundColor Cyan
& $py "test_text_checks.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 5/13 请示/函/纪要三文种 ================" -ForegroundColor Cyan
& $py "test_doc_types.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 6/13 离线预览（自绘分页） ================" -ForegroundColor Cyan
& $py "test_paint.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 7/13 PDF 字体嵌入 ================" -ForegroundColor Cyan
& $py "test_pdf_fonts.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 8/13 分层依赖（REQ-01 守门） ================" -ForegroundColor Cyan
& $py "test_layers.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 9/13 边界：200 页大稿 / 只读目录 ================" -ForegroundColor Cyan
& $py "test_bounds.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 10/13 设置页四宫格（REQ-20） ================" -ForegroundColor Cyan
& $py "test_theme_cards.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 11/13 批次30 界面收口（v2.28） ================" -ForegroundColor Cyan
& $py "test_ui_28.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 12/13 批次31 头部/设置两栏/在线字体（v2.29） ================" -ForegroundColor Cyan
& $py "test_ui_31.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 13/13 批次32 空列表/设置三页/头部同款字（v2.30） ================" -ForegroundColor Cyan
& $py "test_ui_32.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
Write-Host "================ 14/14 界面硬编码闸门（style_lint） ================" -ForegroundColor Cyan
# 放行标准：命中数 ≤ style_lint_baseline.json（只许降不许升）；清完后改跑 --strict
& $py "style_lint.py"
if ($LASTEXITCODE -ne 0) { $bad = 1 }

Write-Host ""
if ($bad -ne 0) {
    Write-Host "发现差异，按上面的表逐条查（不要直接重建基线）。" -ForegroundColor Yellow
    exit 1
}
Write-Host "全部通过。" -ForegroundColor Green
exit 0

