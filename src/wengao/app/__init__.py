# -*- coding: utf-8 -*-
"""应用服务层：不依赖 Tk 的业务编排。

为什么单独有一层（报告 O21 的第一步，也是 O09 的落点）：

- `infra` 只放「不认识公文」的底座（路径、原子写、日志、配置）；
- `doc` / `check` 是纯粹的业务算法；
- **`app` 才是「把算法串成一次作业」** —— 作业状态机（gw_job）、
  校验结果导出（gw_check_export）、诊断聚合。
- `ui` 只能用 `app` 与下面的层，`app` **不许** import `ui`，也不许 import `main`。

这条线由 `tests/test_layers.py` 扫 import 守着：作业服务一旦反向
依赖界面，「同一次作业在 GUI 和 CLI 里行为不一致」就会重新长回来。
"""
