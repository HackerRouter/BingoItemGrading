# compare/ —— 比对（未启用）

「比对」= 从其他项目取同类数据进行比较。它同样要求一份参考文件，且参考文件
必须与本次运行的场景相同（带场景指纹）；参考文件放在 `checks/refs/`、不入库。

目前没有启用中的比对项：跨项目验证（例如与 ItemDifficultyCalibration 对照）
已被决策为「不进入测试套件、作为人工审查输入」，而「把分歧清单接成可重复执行
的 audit」属于工具（`tools/`），不属于检查。该工具已落在
`ItemDifficultyCalibration/tools/compare.py`：只读本仓库全库评分快照的
`item / whole_cost_tu / route / route_label / score`，输出顺序核对与冲突报告，
不读本仓库的动作图、成本常量或分数逻辑。

将来接入时：在本目录放 pytest 模块，参考文件放 `checks/refs/<name>/`，并遵守
`checks/README.md` 的约定（跳过必告警、只读、场景指纹校验）。
