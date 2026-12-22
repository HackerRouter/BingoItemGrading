# checks/ —— 依赖检查 · 自检 · 比对

这里存放三类**不是严格单元测试**的检查。它们的共同点是**依赖外部可变状态**：
上游产物、自己前序产物、或别的项目生成的数据。它们既不是 hermetic，也不是
无状态的测试单元；失败时往往说明「场景/数据变了」，而不是「代码错了」。

真正的测试在 `tests/`：纯逻辑、独立构造输入、无外部依赖。

## 三类检查

| 目录 | 名称 | 期望值从哪来 | 检查什么 |
|---|---|---|---|
| `upstream/` | 依赖检查 | 上游产物（`data/upstream/<pack>`） | 上游数据是否存在、字段形状是否改变 |
| `self/` | 自检 | 自己上次的结果快照（`checks/refs/`）或前序产物（`data/stats` / `build/`） | 自己的结果有没有变化 |
| `compare/` | 比对 | 其他项目的同类数据 | 与别的项目交叉对照（目前未启用） |

## 参考文件（`checks/refs/`）

三类检查都要求**一份参考文件必须存在**，且参考文件与本次运行的场景相同。
参考文件与本仓库的场景绑定（`pack_version` + 输入指纹），**不入库**
（`.gitignore` 已忽略 `/checks/refs/`）：它们不是通用推算模型的一部分，入库
会污染 git 历史，也会影响其他场景的检查。

参考文件必须带场景指纹（`inputs_digest`，来自
`actionsets.digest_inputs`）。检查前先比对指纹：不一致说明参考与当前场景
不匹配，**失败**并提示刷新，不静默通过。

- `checks/refs/anchors.json`：路线锚点清单（`bg audit` 与 `self/test_route_anchors.py` 共同读取）。
- `checks/refs/grade_baseline_26.3.csv` + `grade_baseline_26.3.meta.json`：全库评分基线。

## 运行

```powershell
# 全部检查（依赖缺失的会告警并跳过）
.\.venv\Scripts\python.exe -m pytest checks -q -o addopts=""

# 只跑某一类
.\.venv\Scripts\python.exe -m pytest checks/upstream -q -o addopts=""
.\.venv\Scripts\python.exe -m pytest checks/self -q -o addopts=""
```

`pyproject.toml` 的 `testpaths` 只含 `tests`，所以默认 `pytest` 不会收集这里，
二者互不干扰。

## 刷新参考文件

参考文件是显式刷新，不是检查的副作用：

```powershell
# 1. 全库评分基线（位置参数 = grade --all 的 JSON 产物）
.\.venv\Scripts\bg.exe grade --all --pack-version 26.3 --stats-index --out build/all_<date>.json
.\.venv\Scripts\python.exe -m checks.self.test_grade_baseline build/all_<date>.json

# 2. 路线锚点：bg audit 报告候选与漂移，手工更新 checks/refs/anchors.json 的锚点与 scenario 指纹
.\.venv\Scripts\bg.exe audit --pack-version 26.3
```

## 约定

- **跳过必告警**：任何 `requires(...)` 在依赖缺失时先 `warnings.warn` 再 skip；
  不允许静默跳过（否则检查会看起来「全绿」）。
- **只读、无共享写入**：检查不得往 `data/`、`build/`、`checks/refs/` 写中间产物；
  需要临时输出用 `tmp_path`。
- **共享夹具**：真实数据夹具（`ctx` / `snapshot_26_3`）只在这里定义，
  `tests/` 不再持有（`tests/conftest.py` 已移除）。
