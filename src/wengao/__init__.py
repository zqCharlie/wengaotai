# -*- coding: utf-8 -*-
"""文稿台源码包。

v4.1.9 起 `src/` 下的 32 个 gw_* 模块按职责收成四个子包（质检第五节 S5）：

    infra/   基础设施：路径、规则文件定位、令牌、日志、诊断、迁移、更新器
    doc/     文档引擎：解析、版式、写入、量宽、分页、字体 PDF、绘制
    check/   校验：判据核对、几何核对、诊断包
    ui/      界面：通用控件、手册、预览、节点条、向导、作业

模块名一律保持原样（`gw_engine` 仍叫 `gw_engine`），只多一层包前缀。
129 处 import 因此只改前缀、不改名字，diff 里一眼看清改的是什么，
也不至于在 `git log -S gw_engine` 里断掉历史。

分层约定（`tests/test_layers.py` 会盯着）：

    infra  ← 谁都可以用，它不反向依赖任何人
    doc    ← 可以用 infra，不许用 ui
    check  ← 可以用 doc、infra，不许用 ui
    ui     ← 都可以用

写新代码请用完整路径 `from wengao.doc import gw_engine`，
别写 `import gw_engine`——顶层已经没有这个模块了。
"""
