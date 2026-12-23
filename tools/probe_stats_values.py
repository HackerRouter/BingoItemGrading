"""比对统计产物的结构集合与来源索引的战利品表路径，找出映射缺口。

输出写 UTF-8 文件。只读，不改任何东西。
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    stats_dir = Path(sys.argv[1])
    out = Path(sys.argv[2])

    def by_dimension(name: str):
        """`result` 按维度分；逐个维度给出 `(维度, 内容)`。"""
        return (json.loads((stats_dir / name).read_text(encoding="utf-8")).get("result") or {}).items()

    lines: list[str] = []

    for dimension, body in by_dimension("structure-spacing.json"):
        lines.append(f"\n== {dimension} structure-spacing groups")
        for group in body.get("groups") or []:
            configured = group.get("configured") or {}
            lines.append(
                f"{str(group.get('set')):<44} count={group['count']:>4} "
                f"spacing={configured.get('spacingChunks')} "
                f"sep={configured.get('separationChunks')} "
                f"meanNN={group.get('meanNNBlocks')} ids={group.get('structureIds') or []}"
            )

    for dimension, body in by_dimension("biome-histogram.json"):
        lines.append(f"\n== {dimension} surface biomes (share>=0.5)")
        for biome in body["surface"]["biomes"]:
            if biome["share"] >= 0.5:
                lines.append(f"{biome['id']:<44} {biome['share']:>7.3f}%")
        underground = body["underground"]
        lines.append(f"\n== {dimension} underground biomes (top 12)")
        for biome in underground["biomes"][:12]:
            lines.append(f"{biome['id']:<44} {biome['share']:>7.3f}%")
        lines.append(f"columns={underground['columns']} sameAsSurface={underground['sameAsSurface']}")

    # 矿石按维度分文件，再按群系分行；每个群系列产量最高的三种。
    for path in sorted(stats_dir.glob("ore-stats.*.json")):
        for dimension, body in by_dimension(path.name):
            lines.append(f"\n== {dimension} ores（{body['chunks']} 区块；每群系前三种，每区块块数）")
            for biome in body.get("biomes") or []:
                cells = (biome.get("exposure") or {}).items()
                tops = sorted(cells, key=lambda kv: -(kv[1].get("avgPerChunk") or 0.0))[:3]
                text = "  ".join(
                    f"{ore.split(':', 1)[-1]}={cell.get('avgPerChunk') or 0.0:.3f}"
                    f"(空气 {cell.get('airPct') or 0.0:.1f}%)"
                    for ore, cell in tops
                )
                lines.append(f"{biome['id']:<44} chunks={biome.get('chunks'):<6} {text}")

    for dimension, body in by_dimension("lava-lakes.json"):
        surface = body.get("surface") or {}
        lines.append(f"\n== {dimension} lava lakes")
        lines.append(f"lakes={surface.get('lakes')} groups={surface.get('groups')}")
        lines.append(f"spacing={surface.get('spacing')}")
        lines.append(f"underground={body.get('underground')}")

    # 来源索引里的战利品表 subject
    index_path = ROOT / "build" / "26.3" / "source_index.jsonl"
    lines.append("\n== source_index loot_table subjects")
    subjects: Counter = Counter()
    if index_path.exists():
        for line in index_path.read_text(encoding="utf-8").splitlines()[1:]:
            record = json.loads(line)
            if record["source_type"] == "loot_table":
                subjects[record["subject"]] += 1
    for subject, count in subjects.most_common():
        lines.append(f"{count:>4}  {subject}")

    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{out}  {out.stat().st_size} bytes, {len(lines)} lines")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
