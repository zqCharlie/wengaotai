# -*- coding: utf-8 -*-
"""校验层：判据核对（gw_check）、几何核对（gw_geom）、诊断包（gw_diag）。

只读文件、只出结论，不改内容。可以用 doc/ 与 infra/，不许反向依赖 ui/。

`gw_diag` 放在这里而不是 infra/：它要读稿件的属性摘要，天然依赖 doc/gw_engine，
而 infra/ 的约定是「谁都不依赖」。
"""
