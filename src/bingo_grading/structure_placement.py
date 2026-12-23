"""结构放置规则：从数据包的 `worldgen/` 推「去哪、能不能碰上」。

采集侧测的是「起点到起点」的最近邻，且按**结构集合**合并。有三件事它答不了，
而放置规则写得很明白：

- **同心环**（末地要塞）：第一圈的座数与半径是定值，玩家从世界原点附近出发，
  与「两座要塞相距多远」无关；
- **一个集合里抽哪个变体**（下界要塞 / 堡垒遗迹）：按 `weight` 抽，抽中的变体
  在该群系不能生成时换剩下的重抽（`ChunkGenerator.createStructures`）；
- **稀有的地形特征**（沙漠水井）：每区块千分之一，采样常常只碰到一两处甚至没有。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

from . import paths

BLOCKS_PER_CHUNK = 16


@lru_cache(maxsize=None)
def _read(path: str) -> dict:
    file = Path(path)
    if not file.is_file():
        return {}
    doc = json.loads(file.read_text(encoding="utf-8"))
    return doc if isinstance(doc, dict) else {}


def _file(root: Path, folder: str, ident: str) -> str:
    namespace, _, name = ident.rpartition(":")
    return str(root / (namespace or "minecraft") / folder / f"{name}.json")


def _structure_set(root: Path, set_id: str) -> dict:
    return _read(_file(root, "worldgen/structure_set", set_id))


def structure_sets(pack: str) -> list[dict]:
    """数据包里全部结构集合，字段同采集侧 `structure-sets.json` 的 `sets[]`。"""
    out = []
    for file in sorted(paths.datapack(pack).path.glob("*/worldgen/structure_set/**/*.json")):
        namespace, _, rest = file.as_posix().rpartition("/worldgen/structure_set/")
        doc = _read(str(file))
        out.append(
            {
                "id": f"{namespace.rpartition('/')[2]}:{rest.removesuffix('.json')}",
                "structures": [entry.get("structure") for entry in doc.get("structures") or ()],
                "spacing": (doc.get("placement") or {}).get("spacing"),
            }
        )
    return out


def input_files(pack: str) -> list[Path]:
    """本模块读的全部文件，给动作图的输入指纹用。"""
    root = paths.datapack(pack).path
    folders = (
        "worldgen/structure_set",
        "worldgen/structure",
        "worldgen/configured_structure_feature",
        "tags/worldgen/biome",
        "worldgen/placed_feature",
        "worldgen/biome",
    )
    return sorted(
        file
        for folder in folders
        for file in root.glob(f"*/{folder}/**/*.json")
    )


# ---------------------------------------------------------------- 同心环


def first_ring_distance(placement: Mapping) -> float | None:
    """从世界原点到最近一座同心环结构的期望距离（格）；不是同心环返回 `None`。

    第一圈共 `spread` 座，半径（区块）各自独立均匀分布在 `4d ± 1.25d`
    （`ChunkGeneratorStructureState.generateRingPositions`，`d` 是 `distance`）。
    `n` 个均匀分布的最小值期望是 `下界 + 宽度 ÷ (n + 1)`；第二圈从 `8.75d` 起，
    不会更近。落点随后会吸附到 112 格内的合适群系，方向不定，不计。
    """
    if str(placement.get("type") or "").rpartition(":")[2] != "concentric_rings":
        return None
    distance, spread, count = (placement.get(key) for key in ("distance", "spread", "count"))
    if not all(isinstance(value, (int, float)) and value > 0 for value in (distance, spread, count)):
        return None
    ring = min(int(spread), int(count))
    return (2.75 * distance + 2.5 * distance / (ring + 1)) * BLOCKS_PER_CHUNK


def ring_distance(pack: str, set_id: str) -> float | None:
    """某结构集合按同心环放置时，到最近一座的期望距离（格）。"""
    root = paths.datapack(pack).path
    return first_ring_distance(_structure_set(root, set_id).get("placement") or {})


# ---------------------------------------------------------------- 变体占比


def _expand(root: Path, entry: object, seen: set[str]) -> set[str]:
    """群系条目 → 群系 id 集合；`#` 开头的是标签，可以嵌套。"""
    if isinstance(entry, list):
        return set().union(*(_expand(root, item, seen) for item in entry)) if entry else set()
    if isinstance(entry, Mapping):
        entry = entry.get("id")
    if not isinstance(entry, str):
        return set()
    if not entry.startswith("#"):
        return {entry if ":" in entry else f"minecraft:{entry}"}
    tag = entry[1:]
    if tag in seen:
        return set()
    seen.add(tag)
    return _expand(root, _read(_file(root, "tags/worldgen/biome", tag)).get("values") or [], seen)


def _biomes(root: Path, structure: str) -> set[str]:
    for folder in ("worldgen/structure", "worldgen/configured_structure_feature"):
        doc = _read(_file(root, folder, structure))
        if doc:
            return _expand(root, doc.get("biomes"), set())
    return set()


def variant_shares(
    pack: str, set_id: str, biome_fractions: Mapping[str, float]
) -> dict[str, float]:
    """一处结构是各变体的机率，合计 1；数据不全时返回空字典。

    在每个群系里，只有能在那里生成的变体参与，按 `weight` 归一——「抽中不能生成的
    就换剩下的重抽」与此等价。堡垒遗迹不能生成在玄武岩三角洲，那里全是要塞，
    所以要塞的占比高于 2/5。
    """
    root = paths.datapack(pack).path
    weights: dict[str, float] = {}
    for entry in _structure_set(root, set_id).get("structures") or ():
        weight = entry.get("weight", 1)
        if isinstance(entry.get("structure"), str) and isinstance(weight, (int, float)):
            weights[entry["structure"]] = float(weight)
    biomes = {name: _biomes(root, name) for name in weights}
    if not weights or not all(biomes.values()):
        return {}
    shares = dict.fromkeys(weights, 0.0)
    for biome, fraction in biome_fractions.items():
        able = [name for name in weights if biome in biomes[name]]
        total = sum(weights[name] for name in able)
        if total <= 0 or fraction <= 0:
            continue
        for name in able:
            shares[name] += fraction * weights[name] / total
    total = sum(shares.values())
    return {name: share / total for name, share in shares.items()} if total > 0 else {}


# ---------------------------------------------------------------- 稀有地形特征


# 会改变「每区块几次」的修饰：出现任何一个，单看 `rarity_filter` 就不够。
_COUNTING = frozenset({"count", "noise_based_count", "noise_threshold_count", "count_on_every_layer"})


def rarity_chance(pack: str, feature: str) -> float | None:
    """`placed_feature` 平均几个区块试一次；不是单纯的 `rarity_filter` 时返回 `None`。"""
    doc = _read(_file(paths.datapack(pack).path, "worldgen/placed_feature", feature))
    kinds = [
        (str(step.get("type") or "").rpartition(":")[2], step.get("chance"))
        for step in doc.get("placement") or ()
        if isinstance(step, Mapping)
    ]
    chances = [chance for kind, chance in kinds if kind == "rarity_filter"]
    if len(chances) != 1 or any(kind in _COUNTING for kind, _ in kinds):
        return None
    chance = chances[0]
    return float(chance) if isinstance(chance, (int, float)) and chance > 0 else None


def feature_distance(
    pack: str, feature: str, biome_fractions: Mapping[str, float]
) -> float | None:
    """到最近一处稀有地形特征的期望距离（格）；推不出返回 `None`。

    每区块机率 = Σ（引用它的群系面积占比）÷ `chance`，按泊松点过程取 `0.5/√λ`。
    地面不合适（水井要整片沙子）而放弃的情况没有计入，所以略偏近。
    """
    chance = rarity_chance(pack, feature)
    if chance is None:
        return None
    root = paths.datapack(pack).path
    area = sum(
        fraction
        for biome, fraction in biome_fractions.items()
        if any(
            feature in (step if isinstance(step, list) else [step])
            for step in _read(_file(root, "worldgen/biome", biome)).get("features") or ()
        )
    )
    return 0.5 / (area / chance) ** 0.5 * BLOCKS_PER_CHUNK if area > 0 else None
