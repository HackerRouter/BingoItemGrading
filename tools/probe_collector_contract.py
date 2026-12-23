"""盘点采集侧产物的元数据完整性与契约缺口。

关心的点：版本、种子、范围、单位、维度、可复算所需的标识是否都落盘。
只读。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

run = Path(sys.argv[1])
print(f"运行目录 {run.name}")
print()

summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
print("summary 全部字段：")
print(json.dumps(summary, ensure_ascii=False, indent=1)[:1200])
print()

print("各分析器顶层字段是否有版本/种子/配置：")
for path in sorted(run.glob("*.json")):
    doc = json.loads(path.read_text(encoding="utf-8"))
    keys = sorted(doc)
    has = {name: (name in doc) for name in ("version", "minecraftVersion", "seed", "pack", "config", "jarSha256", "range", "areaSpec")}
    print(f"  {path.name:<34} {keys}")

print()
print("area 字符串：")
for path in sorted(run.glob("*.json")):
    doc = json.loads(path.read_text(encoding="utf-8"))
    print(f"  {path.name:<34} area={doc.get('area')!r}")
    print(f"  {'':<34} dimensions={doc.get('dimensions')}")

print()


def by_dimension(name: str):
    """新版产物的 `result` 按维度分；逐个维度给出 `(维度, 内容)`。"""
    doc = json.loads((run / name).read_text(encoding="utf-8"))
    return (doc.get("result") or {}).items()


print("entity-census 的 note 与聚类口径：")
for dimension, body in by_dimension("entity-census.json"):
    print(f"  {dimension}: note={body.get('note')!r} clustering={body.get('clustering')}")

print()
print("ore-stats 的 note（按维度分文件）：")
for path in sorted(run.glob("ore-stats.*.json")):
    for dimension, body in by_dimension(path.name):
        print(f"  {dimension}: note={body.get('note')!r}")
        print(f"    minChunks={body.get('minChunks')} reliableBiomes={body.get('reliableBiomes')}")

print()
print("structure-spacing 的 note：")
for dimension, body in by_dimension("structure-spacing.json"):
    groups = body.get("groups") or []
    print(f"  {dimension}: note={body.get('note')!r}")
    print(f"    单个 group 字段={sorted(groups[0]) if groups else []}")

print()
print("lava-lakes 的 note 与字段：")
for dimension, body in by_dimension("lava-lakes.json"):
    print(f"  {dimension}: note={body.get('note')!r}")
    print(f"    yThreshold={body.get('yThreshold')} minLakeSize={body.get('minLakeSize')}")
