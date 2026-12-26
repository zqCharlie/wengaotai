# -*- coding: utf-8 -*-
"""自动更新客户端配置（迭代10 · v4.0.9；迭代11 起客户端不再提供更新设置）。

- `APP_VERSION` 必须与 `main.VERSION` 一致（发布前跑 `release/tools/bump_version.py` 可一次同步）。
- 迭代11：「更新不允许在客户端设置」——更新源 / 间隔 / 是否自动检查只读本文件，
  设置窗里不再有「更新」页；正式发布时改这里再重新打包（或用管理员环境变量临时覆盖，见下）。
- `MANIFEST_URLS`：更新源清单（按顺序探测、单源失败回退），当前为 Gitee 主源 + GitHub 镜像源。
- `AUTO_UPDATE` / `CHECK_INTERVAL_HOURS` / `ALLOW_LOCAL_SOURCES`：构建期默认值。
- 管理员排障 / 测试环境变量（不写入用户设置）：
    GONGWEN_UPDATE_URLS           覆盖更新源（分号或换行分隔）
    GONGWEN_UPDATE_ALLOW_LOCAL=1  允许 http / UNC / 本地路径源（仅可信内网）
    GONGWEN_UPDATE_AUTO=0         临时关闭自动检查
    GW_DISABLE_UPDATE=1           不启动更新管理器
- `TRUSTED_KEYS`：Ed25519 manifest 验签公钥（key_id → 64 位十六进制公钥）。
  对应私钥在 `release/keys/update_private.key`（仓库根相对路径；工作区里即
  `source_v3.7.2/release/keys/`），只用于发布签名，不会打进 EXE，也不进公开仓库；
  请离线保管，泄露后轮换密钥。
"""
APP_NAME = "WengaoTai"          # 仅字母数字与 ._-，用作更新工作目录与清单校验
EXE_NAME = "文稿台.exe"
APP_VERSION = "4.1.11"
STATE_CHANNEL = "stable"

# 是否在启动后自动检查并定时检查（False 时只能从帮助菜单手动检查）
AUTO_UPDATE = True
# 自动检查间隔（小时，1–720；越界会被夹取，非法值按 24 小时）
CHECK_INTERVAL_HOURS = 24
# 允许 http / UNC / 本地路径更新源（公网源请保持 False，必须 https）
ALLOW_LOCAL_SOURCES = False
# 更新成功后备份保留份数（1–50，只轮转清理更旧备份；上游 win-auto-update ≥ v1.4.5）
BACKUP_KEEP_COUNT = 3
# 更新拒绝策略（上游 win-auto-update v1.5+ 的三档策略，取值 "balanced" / "strict"）：
#   balanced（默认）：elevated 安装、受保护目录、抗回滚三项易误伤规则只提示不阻断；
#                    文稿台另外在替换脚本写出后收窄其 ACL，从根上消除脚本劫持风险，
#                    因此不再需要「以管理员运行就一律拒绝」。
#   strict：恢复旧口径，三项全部硬拒绝（企业管控 / 安全敏感场景显式使用）。
# 排障环境变量：GONGWEN_UPDATE_POLICY=strict 可临时切到严格模式。
UPDATE_POLICY = "balanced"

# 更新清单地址：Gitee 主源 + GitHub 镜像源（按顺序探测，单源失败自动回退另一源）
MANIFEST_URLS = [
    # Gitee 主源：独立仓库 zqcharlie9/wengaotai 的 master 分支（迭代12 起优先）
    "https://gitee.com/zqcharlie9/wengaotai/raw/master/update/latest.json",
    # GitHub 镜像源：独立仓库 zqCharlie/wengaotai 的 master 分支（与 Gitee 同模式，不用旧项目 win-auto-update）
    "https://raw.githubusercontent.com/zqCharlie/wengaotai/master/update/latest.json",
]

# 发布签名公钥（由 release/tools/keygen.py 生成，与私钥一一对应）
TRUSTED_KEYS = {
    "d45138d83305519a": "0c52724851050cf0e5859227bfd56bab362b693c45a5de7821731503af1cdde2",
}
