"""`:smelt` 生物掉落变体：用打火石点燃后击杀，产出熟食。"""

from __future__ import annotations

from bingo_grading.case.sources import ActionBundle
from bingo_grading.plan.actions import MODE_ONCE
from bingo_grading.sources.actions import mobs
from bingo_grading.sources.actions.graph import GraphActions
from bingo_grading.sources.index import SourceRecord


def _record(rule_ref: str, item: str = "minecraft:cooked_chicken") -> SourceRecord:
    return SourceRecord(
        item=item,
        source_type="mob_drop",
        subject="minecraft:chicken",
        route="surface",
        prereq=("world:minecraft:overworld",),
        biomes=(),
        notes=(),
        cycles=(),
        probabilistic=False,
        probability=None,
        is_reverse=False,
        primary_source_hint=None,
        rule_ref=rule_ref,
        family="loot",
        truncated=False,
        stat_subject="minecraft:chicken",
    )


def test_smelt_variant_is_detected_from_rule_ref() -> None:
    assert mobs._is_smelt_drop(_record("loot:data/minecraft/loot_table/entities/chicken.json#p1e0:smelt"))
    assert mobs._is_smelt_drop(
        _record("loot:data/minecraft/loot_table/entities/guardian.json#p2e0:smelt:minecraft:cod")
    )
    assert not mobs._is_smelt_drop(
        _record("loot:data/minecraft/loot_table/entities/chicken.json#p1e0")
    )


def test_smelt_requirement_is_flint_and_steel_once() -> None:
    graph = GraphActions(label="t", bundle=ActionBundle(label="t"))
    graph.visit = None
    required = mobs._smelt_requirement(
        _record("loot:data/minecraft/loot_table/entities/chicken.json#p1e0:smelt"),
        graph,
    )
    assert [(req.item, req.mode) for req in required] == [
        ("minecraft:flint_and_steel", MODE_ONCE)
    ]
    assert mobs._smelt_requirement(
        _record("loot:data/minecraft/loot_table/entities/chicken.json#p1e0"),
        graph,
    ) == ()
