# -*- coding: utf-8 -*-
"""界面侧基线：每套主题下所有控件的位置尺寸必须一模一样（REQ-21）。

采集与比对只有一份实现，在 `src/gw_geomui.py` 里——打包后的
`文稿台.exe --ui-geometry` 走的是同一份代码。本脚本只是开发机上的入口，
负责把基线指到 `tests/baseline/ui_geometry.json`。

用法：
    python ui_geometry.py                    # 采集 + 与基线比，有差异退出码 1
    python ui_geometry.py --force-baseline   # 重建几何基线（需明确同意）
    python ui_geometry.py --dump             # 只打印当前各主题几何
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

import main as M                     # noqa: E402
from wengao.infra import gw_geomui as G                # noqa: E402

基线文件 = os.path.join(HERE, "baseline", "ui_geometry.json")
快照目录 = os.path.join(HERE, "baseline", "ui_snap")

if __name__ == "__main__":
    sys.exit(G.run(M, sys.argv[1:], baseline=基线文件, snap_dir=快照目录))
