"""几个版本的数据并存时，各版本只用自己的：不能串，也不能互相清空。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bingo_grading import mining_facts, paths
from bingo_grading.case.context.model import _structure_maps
from bingo_grading.stats.structure_registry import StructureRegistry, dump


@pytest.fixture
def two_packs(tmp_path: Path, monkeypatch):
    """`old` 与 `zz`：集合成员不同，石头硬度也不同。`zz` 排在后面，是「猜」会猜到的那个。"""
    monkeypatch.setattr(paths, "STATS_ROOT", tmp_path / "stats")
    monkeypatch.setattr(paths, "UPSTREAM_ROOT", tmp_path / "upstream")
    monkeypatch.setattr(mining_facts, "_active_pack", None)
    for pack, variant, hardness in (("old", "minecraft:a", 1.5), ("zz", "minecraft:b", 3.0)):
        stats = tmp_path / "stats" / pack
        stats.mkdir(parents=True)
        dump(StructureRegistry(pack_version=pack, members={"minecraft:sites": (variant,)}), stats)
        facts = tmp_path / "upstream" / pack / "recipe-analysis" / "facts"
        facts.mkdir(parents=True)
        payload = {"block": "minecraft:stone", "hardness": hardness, "requires_correct_tool": False}
        (facts / "mining.jsonl").write_text(json.dumps({"payload": payload}) + "\n", encoding="utf-8")
    _structure_maps.cache_clear()
    mining_facts._load.cache_clear()
    yield
    _structure_maps.cache_clear()
    mining_facts._load.cache_clear()


def test_each_pack_keeps_its_own_structure_map(two_packs) -> None:
    assert _structure_maps("old").members_of("minecraft:sites") == ("minecraft:a",)
    assert _structure_maps("zz").members_of("minecraft:sites") == ("minecraft:b",)
    assert _structure_maps("missing").members_of("minecraft:sites") == ()


def test_mining_facts_follow_the_active_pack(two_packs) -> None:
    def hardness() -> float:
        return mining_facts.load().of("minecraft:stone").hardness

    assert hardness() == 3.0
    mining_facts.use_pack("old")
    assert hardness() == 1.5
    # 没有这个版本的上游数据时不改，免得把破坏时间全算成 0。
    mining_facts.use_pack("missing")
    assert hardness() == 1.5
    mining_facts.use_pack("zz")
    assert hardness() == 3.0
