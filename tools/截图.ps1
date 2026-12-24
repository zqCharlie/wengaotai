# 给界面拍截图（只在带 Tcl 的 Python 上跑得起来）
# 用法：pwsh -NoProfile -File 工具\截图.ps1 -Name "浅色主界面" [-Theme dark] [-Wait 9]
param(
    [string]$Name = "主界面",
    [string]$Theme = "",
    [int]$Wait = 10,
    [string]$Launch = ""
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = "C:\Users\hspcadmin\AppData\Local\Temp\pyrun\pythonw.exe"
if (-not (Test-Path $py)) { $py = "C:\Users\hspcadmin\AppData\Local\Temp\pyrun\python.exe" }
$outDir = Join-Path $root "文档\截图"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$png = Join-Path $outDir ("{0}.png" -f $Name)

# 换主题靠改设置文件：先备份，截完再还回去
$cfgDir = Join-Path $env:APPDATA "GongwenStudio"
$cfg = Join-Path $cfgDir "settings.json"
$bak = $null
if ($Theme) {
    New-Item -ItemType Directory -Force -Path $cfgDir | Out-Null
    if (Test-Path $cfg) { $bak = Get-Content -LiteralPath $cfg -Raw -Encoding UTF8 }
    $obj = @{}
    if ($bak) { $obj = $bak | ConvertFrom-Json -AsHashtable }
    $obj["theme"] = $Theme
    ($obj | ConvertTo-Json -Depth 6) | Set-Content -LiteralPath $cfg -Encoding UTF8
}

Add-Type -AssemblyName System.Drawing
# 关键：脚本自己必须先声明「我能处理高分屏」，否则 GetWindowRect 拿到的是被系统
# 按 125%/150% 缩小过的逻辑坐标，截出来的图只有窗口的一角（这就是前两批
# 「右栏被裁 160px」的真正原因——不是布局坏了，是量错了）。
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Dpi {
  [DllImport("shcore.dll")] public static extern int SetProcessDpiAwareness(int v);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}
"@
try { [void][Dpi]::SetProcessDpiAwareness(2) } catch { try { [void][Dpi]::SetProcessDPIAware() } catch {} }
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class W {
  [DllImport("user32.dll")] public static extern IntPtr FindWindow(string c, string n);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool MoveWindow(IntPtr h, int x, int y, int w, int t, bool r);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
}
"@

$target = if ($Launch) { $Launch } else { Join-Path $root "src\main.py" }
$proc = Start-Process -FilePath $py -ArgumentList "`"$target`"" -PassThru
Start-Sleep -Seconds $Wait

$h = [W]::FindWindow($null, "文稿台 · 公文排版")
if ($h -eq [IntPtr]::Zero) {
    # 标题带版本号（文稿台 · 公文排版  v2.28），精确匹配一定落空；按「公文排版」认，
    # 且只认这一轮刚起来的进程，别把别的窗口（浏览器、文档）截进来
    foreach ($p in Get-Process | Where-Object { $_.MainWindowTitle -like "*公文排版*" }) {
        if ($p.Id -eq $proc.Id -or -not $Launch) {
            $h = $p.MainWindowHandle
        }
    }
    if ($h -eq [IntPtr]::Zero) {
        foreach ($p in Get-Process | Where-Object { $_.MainWindowTitle -like "*公文排版*" }) {
            $h = $p.MainWindowHandle
        }
    }
}
if ($h -eq [IntPtr]::Zero) {
    Write-Output "没找到窗口"
    Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    if ($Theme -and $bak) { Set-Content -LiteralPath $cfg -Value $bak -Encoding UTF8 }
    exit 1
}

[void][W]::SetForegroundWindow($h)
Start-Sleep -Milliseconds 500
$r = New-Object W+RECT
[void][W]::GetWindowRect($h, [ref]$r)
$w = $r.R - $r.L; $hh = $r.B - $r.T
$bmp = New-Object System.Drawing.Bitmap $w, $hh
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($r.L, $r.T, 0, 0, (New-Object System.Drawing.Size $w, $hh))
$bmp.Save($png, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose()

Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -like "*文稿台*" } |
    Stop-Process -Force -ErrorAction SilentlyContinue
if ($Theme) {
    if ($bak) { Set-Content -LiteralPath $cfg -Value $bak -Encoding UTF8 }
    else { Remove-Item -LiteralPath $cfg -Force -ErrorAction SilentlyContinue }
}
Write-Output "截图：$png（${w}x${hh}）"
