# 文稿台（WengaoTai）v4.1.9

Windows 上的公文排版工具：按 **GB/T 9704-2012** 把 Word 稿件排成标准公文格式（版头、正文、版记、页码到位，原文件不动），支持 docx / doc / rtf / wps 输入，可直接导出 PDF（依赖本机 Word 或 WPS）。

- Gitee（主仓库 / 更新源）：<https://gitee.com/zqcharlie9/wengaotai>
- GitHub（源码与更新源镜像，独立仓库，不再使用旧项目 `win-auto-update`）：<https://github.com/zqCharlie/wengaotai>

## 下载与安装

- 安装包（绿色版，单 exe）：<https://gitee.com/zqcharlie9/wengaotai/releases/tag/v4.1.9>（下载 `WengaoTai-4.1.9-win64.zip`），解压后运行 `文稿台.exe`。
- 用户手册：程序内按 `F1` 或 **帮助 → 用户手册** 打开（内置阅读，离线可用，支持目录跳转、滚动同步与连续滚动阅读；不提供外部在线阅读入口）。「启动时显示用户手册」默认不勾选：全新安装首次打开时会自动展示一次用户手册，但不会勾选该开关；之后启动仅在勾选时自动弹出，可在 **设置 → 主题** 页末勾选，与手册页脚共用同一开关。
- 数据默认保存在 `文稿台.exe` 同级的 `data/` 目录，升级时会自动保留设置、作业记录等便携数据。
- 排版中间稿（`原名_排版.docx` / `.pdf`）存 `data/temp/排版结果/`，批次清单存 `data/jobs/.文稿台-批次.jsonl`，**不写入源文件所在目录**；「导出」保存框默认回到源文件所在目录（结果旁的 PDF 一并复制）。

## 自动更新

客户端内置两个更新源（只读配置 `src/gw_update_config.py`，**客户端设置里不提供更新设置**）：

1. Gitee（主源，优先）  
   `https://gitee.com/zqcharlie9/wengaotai/raw/master/update/latest.json`
2. GitHub（镜像源，回退）  
   `https://raw.githubusercontent.com/zqCharlie/wengaotai/master/update/latest.json`

更新机制：

- 启动约 3 秒后自动检查一次（**每次启动都强制联网核对一次**，不受上次检查 24 小时节流影响；此后自动检查按 24 小时间隔），也随时可从菜单 **帮助 → 检查更新** 手动检查。
- 检查更新弹窗只展示版本对比、按条换行的更新日志与更新包大小，不展示来源地址与顶部小标签。
- 清单 `latest.json` 使用 Ed25519 签名（`key_id = d45138d83305519a`，公钥硬编码在客户端 `src/gw_update_config.py` 的 `TRUSTED_KEYS` 中），客户端先验签再下载；下载后再校验 SHA-256 与大小。
- 安装包先解压到暂存目录，确认 `文稿台.exe` 存在后由批处理脚本在程序退出后替换并重启；替换前自动备份，失败会回滚并写入 `update_result.txt`。
- 替换脚本以**隐藏方式**启动：仅使用 `CREATE_NO_WINDOW` + `STARTUPINFO(SW_HIDE)`，且不把 `DETACHED_PROCESS` 混用（两者同用会让 `robocopy` / `ping` 弹出命令行窗口）；同时剥离 PyInstaller 注入的 `_PYI_*` / `PYINSTALLER_*` 变量，避免新版 EXE 复用旧临时解包目录而弹出 `Error`。
- 两个源按顺序回退：Gitee 不可用或清单无效时自动尝试 GitHub。
- 审计/排障可用环境变量临时覆盖（普通用户无需关心）：`GONGWEN_UPDATE_URLS`、`GONGWEN_UPDATE_AUTO=0`、`GONGWEN_UPDATE_ALLOW_LOCAL=1`。
- 发布私钥 **不在本仓库中**，请自行妥善保管；仓库只包含验签用的公钥。

## 直接从源码运行

需要 Python 3.12（Windows，Tk 8.6）：

```powershell
python -m pip install -r requirements.txt
python src\main.py                     # 图形界面
python src\main.py --cli 输入.docx      # 命令行排版
python src\main.py --ui-geometry       # 界面几何自检
```

主要依赖：`python-docx`、`reportlab`、`Pillow`、`pypdfium2`、`pywin32`、`tkinterdnd2`。

## 构建安装包

```powershell
python -m PyInstaller --noconfirm --clean build\文稿台.spec --distpath ..\dist_v4.1.9 --workpath ..\build_v4.1.9
```

产物：`dist_v4.1.9/文稿台.exe`（单文件，内置手册、规则、图标与更新模块）。

## 发布新版本

发布工具在 `release/tools/`：

```powershell
# 1) 升级版本号（autoupdate.json 与 gw_update_config.py；另同步 main.py / version_info.txt）
python release\tools\bump_version.py 4.1.9

# 2) 构建 exe 后生成带签名的 zip + latest.json（输出到 release/out/github 与 release/out/gitee）
python release\tools\publish_release.py --version 4.1.9 --source gitee --offline-check
#    正式发布时去掉 --offline-check，需设置环境变量 GITEE_TOKEN / GITHUB_TOKEN（repo 写权限）

# 3) GitHub 镜像源：发布到独立仓库 zqCharlie/wengaotai 的 Release，并把 latest.json 提交到 master:update/
```

说明：

- `latest.json` 由发布工具生成并签名；Gitee 源（`gitee-release`）会把 zip 作为 Release 附件上传，清单中的 `url` 是 Release 附件绝对地址，manifest 提交到 `master:update/latest.json`；GitHub 镜像同理使用独立仓库 `zqCharlie/wengaotai` 的 Release 与 `master:update/latest.json`。
- Gitee raw 对较大二进制需要登录，因此 zip 不放在仓库 `update/`，而是放 Releases 附件；`update/` 只保留 `latest.json`。
- Gitee 同版本重发时若旧 Release 已存在，请先删除旧 Release 再发布，避免出现同名重复附件。
- 签名私钥通过 `release/keys/update_private.key` 或 `--sign-key` / 环境变量 `AUTOUPDATE_SIGN_KEY` 提供，切勿提交。

## 目录结构

仓库为全英文工程布局（v4.1.9 起，旧中文目录名已全部改名）：

| 路径 | 内容 |
| --- | --- |
| `src/main.py` | 界面入口（向导、设置、预览、状态机） |
| `src/wengao/infra/` | 基础设施层（配置/路径/日志/迁移/动效/令牌/更新器），11 个模块 |
| `src/wengao/doc/` | 文档层（解析/规则/排版/分页/测量/绘制/PDF/docx 写出），12 个模块 |
| `src/wengao/check/` | 校验层（公文检查/诊断/几何自检），3 个模块 |
| `src/wengao/ui/` | 界面层（主窗/向导/预览/步骤条/手册/作业调度），6 个模块 |
| `update/` | 更新源清单 `latest.json`（最新版本的签名清单） |
| `manual/` | 离线用户手册（`index.html`） |
| `rules/` | 排版判据与 GB/T 9704-2012 参数 |
| `samples/` | 可复现示例稿件 |
| `tests/` | 排版与界面回归脚本（30 个 `test_*.py`）、几何基线 `baseline/`、样稿 `样稿/` |
| `tools/` | 自检与演示脚本 |
| `build/` | PyInstaller 配置（`文稿台.spec`、`version_info.txt`、`app.manifest`） |
| `release/` | 版本号升级、打包签名与发布工具（`autoupdate.json`、`tools/`） |
| `docs/` | 设计与批次记录、过程台账（`开发过程/`） |
| `使用说明.md`、`CHANGELOG.md` | 使用说明与版本记录 |
| `第三方许可/` | 第三方组件授权说明 |

依赖方向固定为 `infra ← doc ← check ← ui`（下层不 import 上层），由
`tests/test_layers.py` 三重守卫（层表 / 允许矩阵 / 跨层反向扫描）拦截违规。

## 版本说明

### v4.1.9
- 校验发现的中文半角标点自动转全角（主送冒号、中文旁括号/引号等）。
- 设置 → 导出页去掉说明文字与留白；四个按钮统一 `secondary` 小号。
- 质检整改：更新器升 win-auto-update v1.4.7（覆盖去 `/PURGE`、备份轮转、拒 elevated 自更新）；标签/release 对齐；更新拦截改 `exported_path`；回归入口可跑绿；表格居中生效；requirements 补 tkinterdnd2；文档版本对齐；示例生成物清理。
- **目录全英文工程布局**：`打包/回归/工具/文档/更新发布/规则/手册/示例` → `build/tests/tools/docs/release/rules/manual/samples`；`release/release/` 收口为 `release/out/`。
- **`src/` 收入 `wengao` 包**：32 个模块按 `infra ← doc ← check ← ui` 四层归位，`tests/test_layers.py` 拦截跨层反向依赖。资源查找链双名兼容（`rules/` 与老名 `规则/`），老客户端 exe 旁的规则目录不受影响。

### v4.1.9

- 排版中间稿（`原名_排版.docx` 与同名 `.pdf`）改存 `data/temp/排版结果/`，批次清单固定写 `data/jobs/.文稿台-批次.jsonl`，源文件所在目录不再出现任何临时文件。
- 「导出」保存框默认定位回源文件所在目录（即使设置了指定输出目录也回源目录），文件名为 `原名_排版.docx`；结果旁的 PDF 一并复制，工作区里的结果保留。
- 「完成后打开目录」与校验报告导出默认打开 / 保存到源文件目录；设置 → 导出页文案同步更新。

### v4.1.7

- 修复「字体样式」里选了 `仿宋_GB2312`、实际生成文档正文却仍是 `仿宋` 的问题：正文与「四级标题」共用同一条字体项（`font_body`），生成配置时后者槽位里的旧字体曾把正文刚选的字体顶掉，现已同步并只写入一次。
- 在「正文」或「四级标题」任一处改字体都会同步生效；旧版设置里残留的旧的四级标题字体加载时自动跟随正文。
- 本机装有 `仿宋_GB2312` 时，生成文档正文按所选写入 `仿宋_GB2312`；未安装时仍按候选链逐级回退并照旧提示。

### v4.1.6

- 全新安装首次打开文稿台（之前没有使用记录）时，自动展示一次用户手册方便新手上手；「启动时显示用户手册」保持不勾选，不会替用户打开该偏好。
- 首次展示后立即保存设置（`manual_show: false`），之后启动不再自动弹出；正常关闭或异常退出都不会重复弹出。
- 之后仅在用户勾选「启动时显示用户手册」（设置 → 主题页末或手册页脚）时每次启动自动打开；已有使用记录的老用户升级后不会自动弹手册。
- 内置用户手册同步更新「第一次用」「设置 → 主题」「常见问题」中关于首次展示与开关默认不勾选的说明。

### v4.1.5

- 用户手册页脚「启动时显示用户手册」默认不勾选（新装不再自动弹出）；勾选后可自动打开，开关与设置页共用。
- 设置 → 主题页精简：去掉「排版过程与报错都会写在这里」「打开用户手册」按钮与「关掉后不再自动弹出…」说明，只保留开关。
- 修复主按钮禁用时悬停后移开仍残留红底、灰字看不清的问题（悬停/移开按可用态恢复底色）。

### v4.1.4

- 用户手册去掉头部「在线阅读」入口（手册只做软件内阅读）。
- 设置 → 主题：「启动时显示用户手册」开关移到主题页最后面（日志之后）。
- 检查更新弹窗精简：去掉顶部「发现新版本」小标签、说明中的「文稿台 vX：」前缀与底部「来源 / 当前版本」信息行；更新日志改为一条一行展示。
- 修复启动时未自动检查更新的问题：启动后的首次自动检查强制联网核对，不再被上一次检查的 24 小时节流挡住。

### v4.1.3

- 帮助菜单：**帮助 → 检查更新**（去掉菜单名末尾省略号）。
- 更新源改为 **Gitee 主源优先、GitHub 独立镜像仓库回退**，不再引用旧项目 `win-auto-update`。
- 修复自动更新 / 重启时弹出命令行、批处理窗口的问题：替换脚本隐藏启动，且不与 `DETACHED_PROCESS` 混用。
- 用户手册：去掉底部「关闭」按钮与副标签、新增「在线阅读」入口（v4.1.4 已去掉）、修复目录跳转偏移与滚动同步，支持连续滚动阅读。

### v4.1.2

- 过渡验证版本（用于验证 v4.1.2 → v4.1.3 真实自动更新的基线）。

### v4.1.1

- 修复自动更新替换完成后新版本启动失败的问题：替换脚本传递给新版本的进程环境剥离 PyInstaller 内部变量（`_PYI_APPLICATION_HOME_DIR` 等），避免新版本复用旧临时解包目录而报 `Error`。
- 补全真实网络端到端更新链路（v4.1.0 → v4.1.1）并发布签名更新包。

### v4.1.0

- 设置窗重整为 **主题 / 导出 / 诊断 / 关于** 四页：
  - “启动时显示用户手册”从“关于”页移到 **主题** 页，点一下即保存；
  - “导出诊断包”从“关于”页单列为 **诊断** 页；
  - 客户端不再提供更新设置，更新源、检查间隔与是否自动检查只由打包配置决定。
- 帮助菜单中 **检查更新** 紧随 **用户手册** 下方。
- 默认接入 GitHub + Gitee 双更新源，新增签名清单发布与端到端自动更新验证。
