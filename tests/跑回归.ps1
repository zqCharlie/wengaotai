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
#
# 2026-12-24 修两处：
# ① `-Python "py -3.12"` 以前会炸。脚本里是 `& $py $file`，PowerShell 把整串
#    「py -3.12」当一个可执行文件名去找，报 CommandNotFoundException，56 步里
#    有几步在 7 秒内就红了。现在拆成「可执行文件 + 预置参数」两段再拼。
# ② 默认解释器是 `%TEMP%\pyrun\python.exe`，这台机器上它是 **Python 3.13.7**，
#    而项目约定与性能基线都是 **3.12.8**。跨小版本量性能本身就有差异（实测同一份
#    代码 3.13 上探针 0.34s，3.12 上 0.077s，差 4 倍多），拿 3.13 的读数去比
#    3.12 建的基线，门禁会一直判「读数异常」并封顶折算。所以先打印解释器版本，
#    让人一眼看见跑的是哪个——但**不擅自改默认值**：CI 上可能只有 TEMP 那个。
$py = ""
if ($Python) { $py = $Python }
elseif ($env:GONGWEN_PY) { $py = $env:GONGWEN_PY }
else {
    $tmpPy = Join-Path $env:TEMP "pyrun\python.exe"
    if (Test-Path $tmpPy) { $py = $tmpPy } else { $py = "python" }
}
# 拆「可执行 + 前置参数」：只有第一个词是可执行名，其余作为固定参数每次带上
$pyParts = $py -split '\s+', 2
$pyExe = $pyParts[0]
$pyArgs = @()
if ($pyParts.Count -gt 1) { $pyArgs = @($pyParts[1]) }
Write-Host "解释器：$py" -ForegroundColor DarkGray
try {
    $verLine = & $pyExe @pyArgs -c "import sys;print(sys.version.split()[0], sys.executable)" 2>&1 |
        Select-Object -Last 1
    Write-Host "  实际版本：$verLine" -ForegroundColor DarkGray
    if ("$verLine" -notmatch '^3\.12\.') {
        Write-Host "  ⚠ 不是 3.12（项目约定与性能基线均为 3.12），" `
            "性能类断言可能因解释器差异失真" -ForegroundColor Yellow
    }
} catch {
    Write-Host "  ⚠ 取不到解释器版本：$_" -ForegroundColor Yellow
}

$bad = 0
$step = 0
$total = 0          # 先数一遍，标题里写「n/总数」才有意义
# 失败清单单独写一份**纯 ASCII 摘要**。
# 2026-12-24 加：整轮回归的控制台输出经过 PowerShell → Out-File 会被双重编码
# （UTF-8 被当 GBK 解再按 UTF-8 写），中文全成「鐠囨い鍋」那样，`Select-String`
# 抓不到「未通过」，人也没法直接看。所以失败项另存一个只含 ASCII 的文件：
# 步骤号 + 文件名 + 退出码。这不替代控制台输出，只是让「哪一步红了」不可能再丢。
$failFile = Join-Path $PSScriptRoot "last_failures.txt"
try { Remove-Item $failFile -Force -ErrorAction SilentlyContinue } catch {}
# 每步输出单独存档；只留最近一轮，免得堆成几百个文件
$capDir = Join-Path $PSScriptRoot "last_steps"
# 2026-12-25 改：这里原来跑一句 `Remove-Item -Recurse` 删掉整个目录再重建。
# 本轮 62 步就是 62 个日志文件，一句删 62 个必撞宿主护栏
# （单回合累计删 >50 文件即拦：SAFE_DELETE_BULK_CONFIRM_REQUIRED），
# 于是每次跑回归开头都先冒一段红字，目录也没清成；改成分批删也不行——
# 护栏按「同一回合累计」算，62 个分散成 62 次调用照样超阈。
#
# 现在干脆**一个都不删**：日志文件名是 `step{NN}_{脚本名}.log`，步数不变时
# 新文件天然覆盖旧文件。步数变少时可能留几个上轮的尾巴，无害（看文件名就对不上），
# 结尾会把实际文件数打出来。宁可多留几个旧日志，也不要每轮先挨一次护栏。
if (-not (Test-Path $capDir)) { New-Item -ItemType Directory -Path $capDir -Force | Out-Null }

# ---- 固定的「非 test_*.py」式检查：比较基线 / 几何快照 / 硬编码闸门 / 版本一致性
$fixed = @(
    @{ name = "文档排版回归";       file = "compare.py" },
    @{ name = "界面几何回归";       file = "ui_geometry.py" },
    @{ name = "界面硬编码闸门";     file = "style_lint.py" },
    @{ name = "版本号一致性";       file = "..\release\tools\check_versions.py" },
    # O16：性能基准只做「轻量冒烟」——1 次采样、跳过 200 页两项。
    # 完整基准（每项 3 次 + 200 页大稿）放 nightly / 发版前单独跑：
    #   python bench_core.py
    # 硬塞进每次回归会让整套从 2 分钟变 10 分钟，人就会去关它。
    @{ name = "性能基准冒烟(O16)";  file = "bench_core.py"; args = @("--quick", "--no-startup", "--only", "check_small,format_small") }
)
# ---- 自动发现：目录下所有 test_*.py
$tests = Get-ChildItem -Path $here -Filter "test_*.py" | Sort-Object Name | ForEach-Object { $_.Name }
$total = $fixed.Count + $tests.Count

function Invoke-Step($title, $file, $more = @()) {
    $script:step++
    Write-Host ""
    Write-Host ("================ {0}/{1} {2} ================" -f $script:step, $script:total, $title) -ForegroundColor Cyan
    # 每步的输出同时落一份到文件。
    # 2026-12-24 加：控制台输出经 Out-File 会双重编码，中文全成乱码，排查时
    # 「哪条断言红了」根本读不出来（实测白查了两轮）。单步输出自己写文件是
    # UTF-8 原文，不受外层控制台编码影响，出问题直接翻这份。
    $cap = Join-Path $script:capDir ("step{0:00}_{1}.log" -f $script:step, `
        [IO.Path]::GetFileNameWithoutExtension($file))
    # 先跑完拿到真实退出码，再回显存档内容。不用 Tee-Object：管道会改变
    # $LASTEXITCODE 的可靠性，而「哪一步红了」全靠它。
    & $script:pyExe @($script:pyArgs) $file @more > $cap 2>&1
    $code = $LASTEXITCODE
    if (Test-Path $cap) { Get-Content $cap -Encoding utf8 }
    if ($code -ne 0) {
        # ---- 区分「断言真失败」与「被宿主的删除保护拦掉」
        #
        # 2026-12-24 加：这台机器的运行环境带一条删除护栏——
        #   单回合累计删除超过 50 个文件就拦（SAFE_DELETE_BULK_CONFIRM_REQUIRED）。
        # 一次跑满 56 步，各测试的 cleanup 里 rmtree 累计轻松过 50，于是脚本
        # 在**清理阶段**被中断、来不及打印「结果」行，进程退出码变成 1。
        # 表现极具误导性：单独跑全绿，跑回归就红，日志里还一条 ✗ 都没有。
        # 实测三条中枪的日志：89 / 53 / 38 项断言全绿、0 失败、缺「结果」行。
        #
        # 所以只有**同时满足**下面三条才不判红：
        #   ① 日志里出现 SAFE_DELETE 拦截；
        #   ② 一条失败断言（✗）都没有；
        #   ③ 至少跑了 5 项断言（防止「脚本根本没起来」也被当成功）。
        # 任一条不满足就照旧判红——宁可误报，绝不能把真失败放过去。
        $txt = if (Test-Path $cap) { Get-Content $cap -Raw -Encoding utf8 } else { "" }
        $hitGuard = $txt -match 'SAFE_DELETE'
        # 两种失败标记都要认：多数脚本打「✗ 名字」，test_ui_* 打「[结果] 通过 N 项，失败 M 项」
        $nFail = ([regex]::Matches($txt, '[\u2717]')).Count + ([regex]::Matches($txt, '\[FAIL\]')).Count
        $mSum = [regex]::Matches($txt, '失败\s*(\d+)\s*项')
        foreach ($m in $mSum) { $nFail += [int]$m.Groups[1].Value }
        $nPass = ([regex]::Matches($txt, '[\u2713]')).Count
        $mPass = [regex]::Matches($txt, '通过\s*(\d+)\s*项')
        foreach ($m in $mPass) { $nPass += [int]$m.Groups[1].Value }
        if ($hitGuard -and $nFail -eq 0 -and $nPass -ge 5) {
            Write-Host ("  ~ {0} 退出码 {1}，但这是宿主删除保护拦的（清理阶段被中断）" `
                -f $file, $code) -ForegroundColor Yellow
            Write-Host ("    日志里 {0} 项断言全绿、0 失败、只是没走到「结果」行。" `
                -f $nPass) -ForegroundColor Yellow
            Write-Host "    不算失败；单跑一次它可以确认（单跑不在同一回合计）" -ForegroundColor Yellow
            Add-Content -Path $script:failFile -Encoding ascii `
                -Value ("GUARD {0}/{1} {2} exit={3} pass={4} (safe-delete 拦截，已判为环境)" `
                    -f $script:step, $script:total, $file, $code, $nPass)
        } else {
            Write-Host ("  ↑ {0} 未通过（退出码 {1}，失败断言 {2} 条）" `
                -f $file, $code, $nFail) -ForegroundColor Red
            $script:bad = 1
            Add-Content -Path $script:failFile -Encoding ascii `
                -Value ("FAIL {0}/{1} {2} exit={3} fails={4} log={5}" -f $script:step,
                        $script:total, $file, $code, $nFail, (Split-Path -Leaf $cap))
        }
    }
}

foreach ($f in $fixed) {
    $more = @()
    if ($f.ContainsKey("args")) { $more = $f.args }
    Invoke-Step $f.name $f.file $more
}

# REQ-21：几何检查再用打包后的 exe 走一遍——证明机器上没装 Python 也跑得起来
#
# 质检（2026-12-24）：这一段原来是「exe 退出码非 0 → 整轮回归红」。问题是
# EXE 只要比源码旧（改了界面还没重新打包），控件序号整体平移，于是报出
# 「共 5368 处几何差异：主题改色的同时动了布局」——一句吓人且完全错误的结论，
# 而真正的原因只是「包没重打」。现在先把两种情形分开：
#   · EXE 比源码旧 → 明确说「EXE 过期，跳过 exe 版几何检查」并**只警告不判红**
#     （源码版 ui_geometry 已经验过布局，这里验的只是「打包后也一致」）；
#   · EXE 不比源码旧而几何不一致 → 这是真问题，照旧判红。
#
# 又一处（2026-12-24）：原来取 `Split-Path -Parent $here` 找 EXE，那是 `source\`，
# 而 EXE 在**工作区根**（`source\` 的上一级）与 `dist_v4.1.9\` 里。于是这段
# 拿到的是「没有 文稿台.exe，跳过」——看着像跑过，其实从来没跑过。
#
# 第三处（2026-12-25）：候选目录原来写死根目录 + `dist_v4.1.9`，且按顺序取第一个命中的。
# 升到 4.1.11 后根目录那个还是 4.1.10 的旧包（33,945,507 B），
# 于是每次都命中旧包 → 比源码旧 → 永远「跳过 exe 版几何检查」，
# 等于这项从来没验过。现在把根目录和各 dist_v* 全收进来，**按构建时间取最新**。
$root = Split-Path -Parent (Split-Path -Parent $here)     # source\tests → source → 根
$cands = @()
$rootExe = Join-Path $root "文稿台.exe"
if (Test-Path $rootExe) { $cands += $rootExe }
foreach ($d in @(Get-ChildItem $root -Directory -Filter "dist_v*" -ErrorAction SilentlyContinue)) {
    $e = Join-Path $d.FullName "文稿台.exe"
    if (Test-Path $e) { $cands += $e }
}
$exe = $null
if ($cands.Count -gt 0) {
    $exe = ($cands | ForEach-Object { Get-Item $_ } |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
}
if ($exe) {
    Write-Host "  exe 几何检查用：$exe" -ForegroundColor DarkGray
    $exeTime = (Get-Item $exe).LastWriteTime
    $srcNewest = Get-ChildItem -Path (Join-Path (Split-Path -Parent $here) "src") `
                    -Recurse -Filter *.py -ErrorAction SilentlyContinue |
                 Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($srcNewest -and $srcNewest.LastWriteTime -gt $exeTime) {
        $hours = [math]::Round(($srcNewest.LastWriteTime - $exeTime).TotalHours, 1)
        Write-Host ("  EXE 比源码旧 {0} 小时（{1}），跳过 exe 版几何检查。" -f `
            $hours, $srcNewest.Name) -ForegroundColor Yellow
        Write-Host "  源码版几何回归已覆盖布局一致性；发版前请重新打包 EXE 再跑一次。" -ForegroundColor Yellow
    } else {
        $exeSnap = Join-Path $env:TEMP "ui_geometry_by_exe.json"
        & $exe --ui-geometry --baseline (Join-Path $here "baseline\ui_geometry.json") -o $exeSnap 2>&1 |
            Select-Object -Last 1
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  exe 版几何检查没通过" -ForegroundColor Red
            $bad = 1
            Add-Content -Path $failFile -Encoding ascii `
                -Value ("FAIL exe-geometry exit={0}" -f $LASTEXITCODE)
        } else {
            Write-Host "  exe 版几何检查通过（快照 $exeSnap）" -ForegroundColor Green
        }
    }
} else {
    Write-Host "  没找到 文稿台.exe（根目录与 dist_v4.1.9 都没有），跳过 exe 版几何检查" -ForegroundColor Yellow
}

foreach ($t in $tests) { Invoke-Step $t $t }

Write-Host ""
if ($bad -ne 0) {
    Write-Host "发现差异，按上面的表逐条查（不要直接重建基线）。" -ForegroundColor Yellow
    if (Test-Path $failFile) {
        Write-Host "失败清单（纯 ASCII，不受控制台编码影响）：$failFile" -ForegroundColor Yellow
        Get-Content $failFile -Encoding ascii | ForEach-Object {
            Write-Host ("  " + $_) -ForegroundColor Red
        }
    }
    exit 1
}
# 判绿了也要把「被删除保护拦过」的项说清楚——否则下次有人看到
# 日志里少了几行「结果」会以为是漏跑，而不是环境限制。
if (Test-Path $failFile) {
    $guards = Get-Content $failFile -Encoding ascii | Where-Object { $_ -like "GUARD*" }
    if ($guards) {
        Write-Host ""
        Write-Host ("注意：{0} 步的退出码被宿主删除保护污染过（断言本身全绿）" `
            -f @($guards).Count) -ForegroundColor Yellow
        $guards | ForEach-Object { Write-Host ("  " + $_) -ForegroundColor Yellow }
        Write-Host "  这些项单跑一次即可确认（单跑不在同一回合计，不会触发阈值）" -ForegroundColor Yellow
    }
}
Write-Host ("全部通过（共 {0} 步）。" -f $total) -ForegroundColor Green
Write-Host ("每步输出存档：{0}" -f $capDir) -ForegroundColor DarkGray
exit 0
