# BUGS · v3.2.1 本机实测轮（2026-12-16 · Windows / 125% 缩放 / Word 已装）

> 触发方式：把源码搬到实体 Windows 机器上，装好 python3.12 + Word，跑全流程 + 161 个可点物 + 真 Word 打开。

| ID | 现象 | 根因 | 证据 | 状态 |
|---|---|---|---|---|
| B7-01 | **带印章的稿子 Word 打不开**，Word 报"文件已损坏" | `_inline_to_anchor` 在 `wp:positionH` 里同时写 `<wp:align>right</wp:align>` 与 `<wp:posOffset>`。OOXML 该节点是"三选一"，双写即 schema 非法；python-docx / lxml 不校验这层选择关系，所以自测 64 例全绿 | `C8-印章_排版.docx` Word 打开 100% 失败；`document.xml` 片段见报告 §4 | 已修：只留 `posOffset`，值按"版心宽 − 图宽 − 4 字"算（A4+28/26 边距 → 3,291,775 EMU ≈ 91.4mm）。修后 Word 打开 2 页正常 |
| B7-02 | **第三步点「导出」什么都没发生**，界面还退回第二步 | `_cta_fire` 第三步调 `wiz.act("export", out=产物路径)` 后顺手调 `start()`；`start()` 开头把页位强制拉回第二步，然后只处理"待排/失败"文件——排版完成后一个都没有，于是打了句"没有需要处理的文件"就结束 | 导出目录 0 个 docx，耗时 0.56s | 已修：新增 `App.export_result()`，走保存框另存已排产物，登记 `wiz.exported`，留在第三步 |
| B7-03 | **发布版预览不可用**：第三步永远停在"正在生成预览…"或直接报"预览组件缺失" | `pypdfium2` 既没进 `requirements`，也没写进 spec 的 `hiddenimports`。源码机碰巧装过，exe 里没有 | 卸载/未装时 `PreviewError NO_ENGINE`；打包目录 `build-v61` 全树搜 `pdfium` 零命中 | 已修：spec 显式收 `pypdfium2`/`_helpers`/`pypdfium2_raw`；新增 `requirements.txt`；另加"PDF 通路失败自动回退内置渲染"（只降一次） |
| B7-04 | 二级窗整体下沉一截（审计偏差 +38px） | `fit_size` 摆的是**外框**左上角，审计与 `winfo_root*` 量的是**客户区**，差值=标题栏+描边（125% 下 38px） | `ui_shell_audit` 六窗全部 (+x,+38) | 已修：`_sheet_done` 摆完按同一口径量一次、按差值补摆；偏差降到 +0（校验/规则 +20，阈值内） |
| B7-06 | 崩溃时弹出 PyInstaller「Unhandled exception in script」，`%APPDATA%\GongwenStudio` 下没有任何 crash 文件 | `_install_crash_handler` 用了 `time.strftime` 但顶部只导入了 datetime/json/os/queue/re/shutil/sys/threading/tempfile/tkinter，没有 `time` → 处理器自身 NameError | Windows 侧 `python src\main.py --diag` 直接复现 `NameError: name 'time' is not defined`；打包 exe 同样卡在弹窗 | 已修：补 `import time`；新增 `crash_test.py` 6 条（处理器不抛异常 / 写出 .log / 含版本行 / 含异常栈 / 含线程栈 / 不夹带文档内容） |
| B7-05 | 顶部节点条在默认窗口下永远走"紧凑档"（圆径 24 而非设计 28） | `tier_of` 门槛 1200，而默认窗 1108 扣留白后节点条只有 1052 设计像素 → 生产环境永远进 std 不了 | 稳定态实测 `tier=cmp`、`圆径 24`；几何基线 257/692/1126 本身是 std 档 | 已修：门槛 1200→1040，紧凑 1000–1199→880–1039，仅显当前标签 760–999→700–879。修后默认窗口 `tier=std`，圆径 28 |
| B7-06 | 125% 缩放下 2px 连接线与勾线看起来"瘦一档" | `px(2)` 四舍五入回 2 物理像素 = 1.6 设计像素 | `stepper_test` PX3/PX7 实测 1 | 已修：节点条描边改 `_stroke()` 向上取整（3 物理 = 2.4 设计） |
| B7-07 | 启动瞬间右侧「待排文件」栏闪没，标题旁冒出一个红「文件 2」 | 降级断点 1070 只比"窗口落定前的瞬时宽 1066"高 4px，卡在刀口上 | 启动第 1 秒截图右栏整块消失 | 已修：`BREAK.left` 1070→1000 |
| B7-08 | 「导出诊断包」把 zip 写到当前工作目录 | 从快捷方式启动时 CWD 是 exe 目录，装到 Program Files 下会写失败，用户只看到"生成失败" | 诊断包曾落在项目目录 | 已修：改保存对话框，默认落到用户主目录；提示语从"路径记在日志里"改成"已保存到 xxx.zip" |

## 未修（记录在案）
- 125% 缩放下 `tk scaling` 与 `S` 双轨并存，窗口落定前约有 1 秒处于"量到 1066 宽"的中间态；B7-07 只是把断点挪开，根治要统一走到 `UI_K` 校准后的那次重排。
- P3 底栏「N 处需确认」按**全批次**累计，右栏「校验结论」按**当前文件**，同屏两个数字口径不同（3 vs 6）。属文案问题，未动。
- 校验结论第 3 条长句在 320 宽栏里被硬截（"有附件说明但没找到附件正…"），缺省略号与换行策略。
- 结构栏段落文字被裁时不加省略号（"提升机关运"）。
