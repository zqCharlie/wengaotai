# Batch 10 · v4.1.10 复检与整改记录

> **本文是 Batch10 的状态总账，请以此为准。**
> 上一份 `Batch9-G1-G9门禁验收记录.md` 是 v4.1.9 的历史快照，不再是当前状态。
>
> - 复检基准提交：Gitee `ceff8e8cf895b95f742910c557105a087a344ed5` / GitHub `50e6092`
>   （v4.1.10 二次重发后）
> - 整改目标版本：**v4.1.11**（开发中，未发布）
> - 记录日期：2026-12-25
> - 环境：Windows 11 · Python **3.12.8**（`C:\Users\hspcadmin\py312\python.exe`）·
>   本机装有 Word（几何/排版用例走真实 Office 路径）

---

## 一、整改清单（13 项）

| 编号 | 优先级 | 来源 | 问题摘要 | 批次 | **状态** |
|---|---|---|---|---|---|
| **N02** | P1 | 新发现 | 提权自更新脚本 ACL 仍授当前用户 F；ACL 检查 fail-open | 10A | ✅ 已闭环 |
| **N03** | P1 | 新发现 | 预览导出超时线程缺少 `pythoncom.CoInitialize()` | 10A | ✅ 已闭环 |
| **N04** | P2 | 新发现 | `paint` 分支绕过 `preflight()`，错码退化并泄漏原始异常 | 10B | ✅ 已闭环 |
| **O20** | P2 | Batch 8A | 设置文件无 schema/迁移/原子写/损坏恢复，`save_settings` 吞异常 | 10C | ✅ 已闭环（5 条全做） |
| **N05** | P3 | 新发现 | 任务中心列表仅鼠标可用，无键盘焦点/导航 | 10F | ✅ 已闭环（`test_taskui_keyboard`） |
| **N06** | P3 | 新发现 | 使用说明/包内说明/tests README 残留旧版本号、步数、主题数 | 10E | ✅ **本轮闭环** |
| **N07** | P3 | 新发现 | Batch9 验收记录与 O09-O19 遗留清单版本/状态失真 | 10E | ✅ **本轮闭环** |
| **U01** | P2 | 界面复查 | 按钮/菜单静态文案仍用省略号（菜单 11 处 + 任务中心 1 处） | 10F | ✅ 已闭环（`test_ui_no_ellipsis`） |
| **U02** | P2 | 界面复查 | 任务中心可缩放却缺最大化/还原、F11、双击头部，仍 `transient(root)` | 10F | ✅ 已闭环（`test_taskui_shell`） |
| **U03** | P3 | 界面复查 | 任务中心底部按钮在 640 宽仅余 48px；动作样式层级不统一 | 10F | ✅ 已闭环（`test_taskui_footer`） |
| **U04** | P3 | 界面复查 | 更新弹窗无初始焦点、无默认 Enter 动作 | 10F | ✅ 已闭环（`test_update_focus`） |
| **U05** | P2 | 体验专项 | 任务中心作业记录化（文种/成功率/输出位置/搜索/复制配置/保留策略） | 10G | ✅ 已闭环（`test_taskui_u05` + 数据层 4 个测试） |
| **U06** | P3 | 体验专项 | 更新说明分组 + 包大小/速度/剩余时间 | 10G | ✅ 已闭环（`test_update_notes_sections` / `test_download_rate` / `test_update_progress_ui` / `test_release_notes_file`） |

**进度：13 / 13 闭环。** 10A/10B/10C/10E/10F/10G 全部完成；待发布 v4.1.11 后再跑 e2e 自动更新。

### 1.1 已取消的批次

- **10D（O21、O22）** 与 **10C 中的 O05/O07** 随 8B 不做而取消。
- 10E/10F/10G 编号保留不重排，便于与既有记录对应。

---

## 二、逐项状态与证据

### 10A · N02 提权自更新 ACL 加固

- 提权时不把当前用户写入脚本 ACL（只留 SYSTEM + Administrators）；
- ACL 收窄失败一律 fail-closed（管理员态拒绝更新），普通态照旧放行；
- 收窄后**回读核对**，不只看命令返回码；
- 消灭 TOCTOU：先建空文件 → 立刻收窄 → 确认 → 才写内容。
- 证据：`deliverables/31-迭代22-Batch10整改/证据/N02真机验证记录.md`，
  EXE 态 DACL 实测只剩 `builtin\administrators` + `nt authority\system`。

### 10A · N03 预览 COM 初始化

- 后台线程自己 `CoInitialize` / `CoUninitialize`，成对发生；
- 失败提示改为「Word/WPS 调用失败（组件未初始化），已改用离线预览」。

### 10B · N04 预览预检统一

- 新增 `gw_preview._guard()` 提到 `paint` 与 `pdf` 两路公共入口，同错码同文案；
- `gw_paint.read_blocks` 补纵深防御（预检不解析 XML，此处是真唯一拦截点）；
- `test_r08` **61 → 97** 项；缺陷注入 4 次打中 23/7/30/1 条；
- 三环境（Win 有 Office / Win 无 Office / Linux 无）× 4 类坏文件 × 2 入口全过。
- 证据：`证据/N04验收记录.md`。

### 10C · O20 设置文件（5 条子项全做）

| # | 要求 | 结果 |
|---|---|---|
| 1 | `gw_settings.py` 集中服务，main 不再直接写文件 | ✅ 5 个读写点收敛 |
| 2 | `schema_version` + 迁移链 | ✅ `SCHEMA = 2`，`{0: v0→v1, 1: v1→v2}` |
| 3 | 原子写 + 失败必须抛 | ✅ 无 `except: pass` |
| 4 | 损坏文件必须留存 | ✅ `corrupt-<ts>` + 一次 toast |
| 5 | 启动只读一次 + 只读快照 | ✅ 读盘 **5 → 2 次**，`ReadOnlySettings` 拒 7 种写 |

- `test_o20_settings.py` **101 项** / `test_o20_wiring.py` **67 项** 全绿；
- 缺陷注入 **13 处**（A1–A7 + B1–B6）全部捕获；
- 真机验证 22 项。
- 证据：`证据/O20验收记录.md`（478 行）。

### 10E · N06 文档过期口径（本轮）

按报告给的逐行清单修，**但报告自身也有两处过期数字**，以实测为准：

| 文件 | 改前 | 改后（实测值） |
|---|---|---|
| `使用说明.md` | `version_info.txt 版本信息（4.1.9.0…）` | 去掉硬编码版本，指向 `bump_version.py` |
| `使用说明.md` | 版记「得在 Word 里手工微调」 | 说明默认贴底 + 降级路径 |
| `使用说明.md` | 「只改两处版本号」 | 改为「17 处，`bump_version` 只覆盖 2 处，`check_versions` 是唯一判据」 |
| `使用说明.md` | 「4 个固定检查、35 个测试、39 步」 | 「**5** 个固定检查、**57** 个 `test_*.py`、**62** 步」 |
| `包内源码包说明.md` | 「271 控件 × 11 主题、35 个测试」 | 「**273** 控件 × 11 主题、**57** 个测试」 |
| `包内源码包说明.md` | 「39 步、4 个固定检查」 | 「**62** 步、**5** 个固定检查」 |
| `tests/README.md` | 「四主题」 | 「**11 套主题**」 |
| `tests/README.md` | 「四套主题下 258 个控件」 | 「**11 套主题下 273 个控件**」 |
| `README.md` | 「35 个 `test_*.py`」 | 「**57** 个」 |

> ⚠ **报告与事实的两处偏差**（记下来，避免下次照抄）：
> 1. 报告说「54 个 `test_*.py`、58 步」，实测是 **57 个、62 步**——报告写作时是那个数，之后又加了测试；
> 2. 报告说 `bump_version.py` 能替代手改版本号，实测它**只改 2 个文件**
>    （`release/autoupdate.json` + `gw_update_config.APP_VERSION`），
>    而 `main.py` 的 `VERSION`、`version_info.txt` 四组、手册徽标等 **11 处不在其覆盖内**。
>    已在文档里写明「`check_versions.py` 才是唯一判据」，不误导读者。

**验证**（报告给的命令，原样执行）：

```
grep -RIn "4\.1\.9\.0\|39 步\|35 个\|四主题\|四套主题\|手工微调" \
     README.md 使用说明.md 包内源码包说明.md tests/README.md
→ 无命中（通过）
```

### 10E · N07 验收记录版本/状态失真（本轮）

| 文件 | 问题 | 处置 |
|---|---|---|
| `docs/Batch9-G1-G9门禁验收记录.md` | 头部写「v4.1.9（未变动）」，且「58/58 步」按当前口径已过期 | 头部加历史快照横幅，标注提交 `da15bdc`、版本「v4.1.9（历史快照，非当前版本）」，并把步数标为「当时步数」 |
| `docs/O09-O19-产品化与性能预算-整改记录.md` | 遗留清单原列 14 项，把 **O01–O04 列为「未实施」**，与 `test_o01_o04.py` 全过矛盾；O20 也已实施 | 移出 O01–O04 与 O20；剩 9 项逐条列原因；标明 O05/O07/O21/O22 属 8B 范围外、O24 属 8E 范围外（用户决定不做，非遗漏） |
| `docs/Batch10-v4.1.10复检与整改记录.md` | 不存在 | **本文件** |

**验证**：

```
grep -RIn "v4\.1\.9（未变动）\|O01.*未实施" docs
→ 无命中（通过）
```

**2026-12-26 追加三处（构建前置排查时撞见，同属 N06 口径类）**：

| 文件 | 问题 | 处置 |
|---|---|---|
| `README.md` | 构建段仍写 `dist_v4.1.10` / `build_v4.1.10`（`autoupdate.json` 的 `paths.dist` 早已是 4.1.11）；分层表数量过期（infra 11 / doc 12 / check 3 / ui 6，且写「`gw_job` 尚未接入主流程」）；依赖链仍写四层 | 路径改 4.1.11；数量改实测 15 / 13 / 4 / **app 3** / 7；依赖链改 `infra←doc←check←app←ui`，注明 42 个模块与 spec 双向核对 |
| `tests/README.md` | 「引擎 < 400 行、四层单向」（实际 < 520 行、五层）；全套说明没写步数 | 改 520 行 + 五层链；全套说明改「5 个固定检查 + 71 个 `test_*.py`，共 76 步」；全量行改用 `-Python` 提示 3.12 |
| `包内源码包说明.md` | `--ui-geometry` 写「271 个控件」（实测基线 `geo` 273 项 × 11 套主题） | 改 273 控件 × 11 套主题 |

### 10F · N05 / U01–U04（界面专项，本轮）

| 项 | 内容 | 测试 |
|---|---|---|
| N05 | 任务中心列表键盘可达（整块 Tab 一次）、上下 / PageUp / PageDown / Home / End、Enter/空格激活、焦点环、右栏翻页 | `test_taskui_keyboard.py` 33 项 |
| U01 | 去掉 12 处写死省略号（菜单 11 + 任务中心 1），运行时进度与截断产出保留 | `test_ui_no_ellipsis.py` 15 项（AST 扫 10 个源文件 / 550 个文案） |
| U02 | 任务中心接 `_sheet_toolwin`：标题栏三键、F11、双击头部、去掉 `transient` | `test_taskui_shell.py` |
| U03 | 底部动作区改「两个描边按钮 + 更多 ▾ 菜单」；640 宽余量 48 → 214 px | `test_taskui_footer.py` 34 项 |
| U04 | 更新弹窗初始焦点落主按钮 + 窗口级 `<Return>`（防重入）；无主按钮态回车无副作用 | `test_update_focus.py` 19 项 |

### 10G · U05 任务中心作业记录化（本轮）

- 数据层：`search_jobs(keyword, status, rows=None)` 复用已加载记录；`filter_rows(rows, status, keyword)`；
  `job_stats(job)` 口径（`finished / success_text / done / effective / skipped`）；
  `cli_command(job, exe, ...)` / `job_config_text(job)`；`cleanup_preview(...)` / `cleanup(...)`（保留策略）。
- 界面层（`gw_taskui.py` 641 → 1262 行）：记录卡 3 行（徽标 / 批次名 / 成功率 / 文件数 / 耗时 / 输出目录）；
  搜索框（占位「搜索文件名或批次」、去抖 180 ms、Ctrl+F 聚焦全选、Esc 有词先清空 `return "break"`）；
  右栏 `显示 x / y 项` 与成功率明细；菜单「复制本次命令」「复制本次配置」「清理历史」；
  清理弹窗三选一 + 数字校验 + 150 ms 去抖预览 + 固定承诺「只删作业记录与日志…」。
- 测试：`test_task_records.py` / `test_task_search.py` / `test_task_cleanup.py` / `test_task_copy.py` /
  `test_taskui_u05.py`。
- 缺陷注入 8 次全部捕获（右栏不传 keyword→3 红；去抖改 0→1 红；Esc 不 break→1 红；
  `keep_ids=[]`→1 红；剪贴板静默→1 红；去掉承诺文案→2 红；去掉数字校验→2 红；无命中不清右栏→4 红）。

### 10G · U06 更新说明分组 + 包大小/速度/剩余时间（本轮）

- 客户端：`normalize_note_sections` 固定 修复→新增→安全、剥前缀、去分号、截 500 / 封顶 50；
  `_note_area` 分组渲染（标题 `修复（N）` 加粗 + 语义色、括号数字 `text_muted`、空组不显示、
  三组全空回退 `notes`、有分组不再重复渲染 `notes`）；标题色按主题令牌 + 对比度收敛（11 主题 ≥ 4.5）。
- 包大小：`show_available` 缺 `size` 显示「更新包大小未知」；
  下载页两行：`45% · 14.2 MB / 32.0 MB` + `速度 2.1 MB/s · 剩余约 8 秒`，250 ms 节流。
- 计算：`DownloadRate(window=3.0, min_span=0.35, stall_after=2.0)`、`speed_text`、`eta_text`、
  `pct_text`、`rate_text`；`_on_progress` 的 `total` 兜底 manifest.size 与 >1% 差异 warn（只记一次）。
- 校验：`app_updater._validate_manifest` 增加 `notes_sections`（非 dict / 非数组 / 非字符串 /
  空串 / >500 字 / >50 项 → `manifest 的 notes_sections 不合法`）。
- 发布端：`make_release.py` / `publish_release.py` `--notes-file`（与 `--notes` 互斥，
  报错指到组/项/原因），分组自动摊平 `notes`，`notes_sections` 在签名前写入，
  `release.notes_sections` 配置走同一套校验。
- 测试：`test_update_notes_sections.py` 40 项 / `test_download_rate.py` 59 项 /
  `test_update_progress_ui.py` 24 项 / `test_release_notes_file.py` 22 项；
  缺陷注入 11 次全部捕获（重复渲染 notes、标题无条数、组顺序反、size 静默省略、
  去节流、_clear 不重置 meter、不做 total 兜底、不建 _rate_lbl、去掉清单校验、
  不写 notes_sections、摊平顺序反）。
- 既有回归：`test_t09_notes` 47 项 / `test_f0_gui` 26 项 / `test_f0_mandatory` 107 项 /
  `test_update_focus` 19 项 / `test_ui_no_ellipsis` 15 项 全部保持通过。

---

## 三、当前验收基线（v4.1.11）

| 项 | 结果 | 命令 |
|---|---|---|
| 全量回归 | **78/78 步全过**（73 个 `test_*.py` + 5 个固定检查；迭代24 新增 `test_iter24_export_progress.py` 后为 79 步，**尚未全量复跑**） | `tests\跑回归.ps1 -Python <py3.12>` |
| `test_layers` | 通过 | 回归第 17 步 |
| `check_versions` | **17 处全一致** | `release\tools\check_versions.py` |
| `style_lint` | 16 处 ≤ 基线 16 | 回归第 3 步 |
| `audit_contrast` | 11 套主题全达标 | `tests\audit_contrast.py` |
| `compare.py` | 16 用例 0 差异 | 回归第 1 步 |
| `ui_geometry.py` | 11 套主题 273 控件全等 | 回归第 2 步 |
| EXE 验收 | **21/21** | `_tools\verify_exe_v419.py --dist dist_v4.1.11` |
| G3-EXE 冒烟 | 全过 | `_tools\smoke_f0_exe.py --dist dist_v4.1.11` |

**当前 EXE**：`dist_v4.1.11/文稿台.exe`，**34,045,675 B**，
SHA256 `3336c3e577d05e4c9addfb1d9cbece3adb4326bf20c4a0159bad475eed883f8d`（2026-12-26 13:52 构建，含 3 个界面缺陷 + 任务中心 5 项 + 下拉框二次点不开 + 排版成品落 tmp + 迭代24 导出目录/多文件导出/进度弹窗）。

> **2026-12-26 重建说明（spec 清单漂移修复）**：本轮构建日志出现
> `ERROR: Hidden import 'wengao.ui.gw_job' not found` —— spec 的 `WENGAO_MODULES`
> 仍写着已迁走的 `wengao.ui.gw_job`（早搬到 `app/` 层），且漏列了新模块
> `gw_settings` / `gw_atomic` / `gw_perf` / `gw_naming` / `gw_conv` / `gw_taskui` /
> `gw_task` / `gw_taskrun` / `gw_job`（9 个）。虽然 `main.py` 全是顶层 import、
> PyInstaller 静态分析能把它们带进去（PYZ TOC 实测 9 个都在），但清单已名存实亡。
> 已把 `WENGAO_MODULES` 改为按层分组、与磁盘一一对应的 42 条，并在
> `tests/test_repo_shape.py` 新增「第八节」磁盘核对闸门（缺/多/条数三项）；
> 同时 `test_layers.py` 补上**反向**核对（原只查「表里的在磁盘上」，漏列不报，
> 因此 `gw_settings` 与 `gw_icons` 一直漏在层表外未被发现），注入实测能红。

---

## 四、DoD 勾选

- [x] 13 项全部关闭，无 P1/P2 残留 —— **13/13**
- [x] N02 双进程 ACL 验证通过；N03 真实 Word/WPS 预览走 pdf 模式
- [x] N04 `test_r08` 在无 Office 环境全绿，坏文件消息无内部异常
- [x] O20 设置 schema/迁移/原子写/损坏恢复单测与回归通过；五项门禁全过
- [x] Windows 真机重跑回归与 EXE 21 项 —— 回归 78 步全过（迭代24 后 79 步未全量复跑）、EXE 21/21（13:52 重建见上）
- [x] 文档无过期版本/步数/功能描述（N06 验证命令无命中）
- [x] Batch10 验收记录对应最终提交哈希 —— 本文记录复检基准 `ceff8e8`
- [x] 界面专项 U01–U04 与 N05 关闭
- [x] 体验专项 U05/U06 关闭

---

## 五、遗留与下一步

13 项全部闭环（2026-12-26）。剩下只有发布：

| 项 | 说明 |
|---|---|
| 发布 v4.1.11 | EXE 已重建并验收；发布后再跑 e2e 自动更新（`_tools/e2e_auto_update_v419.py`） |
| e2e 自动更新 | 发版前先跑 `--notes-file` 测试版本，确认 `latest.json` 同时含 `notes_sections` 与 `notes`、签名可验 |

> **关于 `task_history`**：O20 的迁移骨架已就绪，U05 已把它接进 `SCHEMA = 3` + `_v2_to_v3()`，
> 读取方全部在任务中心（清理弹窗 / 保留策略）。
