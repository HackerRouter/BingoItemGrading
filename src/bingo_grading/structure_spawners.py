"""结构刷怪笼数据的可信边界与试炼刷怪笼参数。

采集侧把结构包围盒内扫到的所有刷怪笼都记到该结构头上，但结构 BB 会与
附近的地牢 / 矿道重叠，于是 `ruined_portal`、`village`、`trial_chambers`
这类结构也出现少量 `mob_spawner|zombie` 之类记录。原版真正放置普通刷怪笼
的结构只有下面这些（源码：`MonsterRoomFeature`、`MineshaftPieces`、
`NetherFortressPieces`、`StrongholdPieces` + 模板 `bastion/...`、
`woodland_mansion/1x1_as2`）。`trial_spawner` 则只在试炼大厅。
"""

from __future__ import annotations

import json
from functools import lru_cache

from . import gamedata, paths

# 结构变体 → 允许的 `mob_spawner|<mob>` 种类。
STRUCTURE_MOB_SPAWNERS: dict[str, frozenset[str]] = {
    "minecraft:mineshaft": frozenset({"cave_spider"}),
    "minecraft:mineshaft_mesa": frozenset({"cave_spider"}),
    "minecraft:monster_room": frozenset({"skeleton", "zombie", "spider"}),
    "minecraft:stronghold": frozenset({"silverfish"}),
    "minecraft:fortress": frozenset({"blaze"}),
    "minecraft:bastion_remnant": frozenset({"magma_cube"}),
    "minecraft:mansion": frozenset({"spider"}),
}

TRIAL_SPAWNER_STRUCTURES: frozenset[str] = frozenset({"minecraft:trial_chambers"})


def allowed(structure: str, key: str) -> bool:
    """`structure_content.spawners_per_start` 的键是否属于这个结构的真实刷怪笼。"""
    kind, _, mob = key.partition("|")
    if kind == "mob_spawner":
        return mob in STRUCTURE_MOB_SPAWNERS.get(structure, frozenset())
    if kind == "trial_spawner":
        return structure in TRIAL_SPAWNER_STRUCTURES
    return False


def filter_counts(structure: str, counts: object) -> dict:
    """过滤掉结构 BB 重叠带来的假刷怪笼键，保留原值。"""
    if not isinstance(counts, dict):
        return {}
    return {key: value for key, value in counts.items() if allowed(structure, key)}


@lru_cache(maxsize=8)
def _trial_totals(pack: str) -> dict[str, float]:
    """实体短名 → 每只试炼刷怪笼一轮的 `total_mobs`（普通难度配置）。"""
    resolved = paths.spawner_config_facts(pack)
    if resolved.layer == paths.MISSING:
        return {}
    path = resolved.path
    if not path.exists():
        return {}
    buckets: dict[str, list[float]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            payload = row.get("payload") or {}
            if payload.get("tier") not in (None, "normal"):
                continue
            difficulty = payload.get("difficulty") or {}
            total = difficulty.get(
                "total_mobs", gamedata.TRIAL_SPAWNER_DEFAULT_TOTAL_MOBS
            )
            if not isinstance(total, (int, float)) or total <= 0:
                total = gamedata.TRIAL_SPAWNER_DEFAULT_TOTAL_MOBS
            for entity in payload.get("entities") or []:
                if not isinstance(entity, dict):
                    continue
                entity_id = entity.get("id")
                if not isinstance(entity_id, str):
                    continue
                buckets.setdefault(entity_id.split(":", 1)[-1], []).append(float(total))
    return {
        name: sum(values) / len(values)
        for name, values in buckets.items()
        if values
    }


def trial_spawner_total_mobs(mob: str, pack: str | None) -> float:
    """该生物在试炼刷怪笼一轮里会刷出的总数；缺数据时用原版默认 6。"""
    if pack:
        totals = _trial_totals(pack)
        name = mob.split(":", 1)[-1]
        value = totals.get(name)
        if value and value > 0:
            return float(value)
    return gamedata.TRIAL_SPAWNER_DEFAULT_TOTAL_MOBS


@lru_cache(maxsize=8)
def trial_eject_profile(pack: str | None, tier: str, table: str) -> tuple[float, float]:
    """一只试炼刷怪笼打完一轮：`(平均刷几只, 吐出这张表的概率)`。

    各配置等权平均。普通档的配置不写 `eject_tables`，用原版默认：钥匙与补给各一半。
    """
    totals: list[float] = []
    shares: list[float] = []
    resolved = paths.spawner_config_facts(pack) if pack else None
    if resolved is not None and resolved.layer != paths.MISSING and resolved.path.exists():
        for line in resolved.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            payload = json.loads(line).get("payload") or {}
            if payload.get("tier") != tier:
                continue
            total = (payload.get("difficulty") or {}).get("total_mobs")
            if not isinstance(total, (int, float)) or total <= 0:
                total = gamedata.TRIAL_SPAWNER_DEFAULT_TOTAL_MOBS
            totals.append(float(total))
            weights = {
                str(row.get("table")): float(row.get("weight") or 0.0)
                for row in payload.get("eject_tables") or ()
                if isinstance(row, dict)
            }
            if sum(weights.values()) > 0:
                shares.append(weights.get(table, 0.0) / sum(weights.values()))
            else:
                shares.append(gamedata.TRIAL_SPAWNER_DEFAULT_KEY_SHARE)
    if not totals:
        return (
            gamedata.TRIAL_SPAWNER_DEFAULT_TOTAL_MOBS,
            gamedata.TRIAL_SPAWNER_DEFAULT_KEY_SHARE,
        )
    return sum(totals) / len(totals), sum(shares) / len(shares)
