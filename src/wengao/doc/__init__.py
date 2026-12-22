# -*- coding: utf-8 -*-
"""文档引擎层：解析、版式、写入、量宽、分页、字体 PDF、绘制。

这一层不碰界面，输入文字与配置、输出 docx 与校验依据。
`gw_engine → gw_docx` 是单向的，反过来不行（`tests/test_layers.py` 会盯着）。
"""
