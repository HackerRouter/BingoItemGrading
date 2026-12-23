"""放置规则：同心环的距离、一个集合里各变体的占比，以及路费怎么用它们。"""

from __future__ import annotations

import json
import math
import random
from types import SimpleNamespace

import pytest

from bingo_grading import paths, structure_placement as placement
from bingo_grading.case.context import CaseContext, Sourced
from bingo_grading.case.context import content as content_module
from bingo_grading.case.context import mobs as mobs_module
from bingo_grading.case.context import structures as structures_module
from bingo_grading.sources.actions.capabilities import _ensure_capability
from bingo_grading.case.sources import ActionBundle, seconds
from bingo_grading.sources.actions.graph import GraphActions
from bingo_grading.sources.template_items import TemplateItems

NETHER = "minecraft:the_nether"
COMPLEXES = "minecraft:nether_complexes"
FORTRESS = "minecraft:fortress"
BASTION = "minecraft:bastion_remnant"
WELLS = "minecraft:desert_wells"


@pytest.fixture
def pack(tmp_path, monkeypatch):
    """最小数据包：要塞哪都行，堡垒遗迹不能在玄武岩三角洲。"""
    root = tmp_path / "data"

    def write(folder: str, name: str, doc: dict) -> None:
        path = root / "minecraft" / folder / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")

    write(
        "worldgen/structure_set", "nether_complexes",
        {
            "placement": {"type": "minecraft:random_spread", "spacing": 14, "separation": 2},
            "structures": [
                {"structure": FORTRESS, "weight": 2},
                {"structure": BASTION, "weight": 3},
            ],
        },
    )
    write(
        "worldgen/structure_set", "strongholds",
        {
            "placement": {
                "type": "minecraft:concentric_rings", "distance": 10, "spread": 6, "count": 128,
            },
            "structures": [{"structure": "minecraft:stronghold", "weight": 1}],
        },
    )
    write("worldgen/structure", "fortress", {"biomes": "#minecraft:has_structure/fort"})
    write("worldgen/structure", "bastion_remnant", {"biomes": ["minecraft:nether_wastes"]})
    write("tags/worldgen/biome/has_structure", "fort", {"values": ["#minecraft:is_nether"]})
    write(
        "tags/worldgen/biome", "is_nether",
        {"values": ["minecraft:nether_wastes", {"id": "minecraft:basalt_deltas", "required": False}]},
    )
    write("worldgen/biome", "desert", {"features": [[], ["minecraft:desert_well"]]})
    write("worldgen/biome", "plains", {"features": [["minecraft:lake"]]})
    write("worldgen/placed_feature", "desert_well", {
        "placement": [{"type": "minecraft:rarity_filter", "chance": 1000}, {"type": "minecraft:biome"}],
    })
    write("worldgen/placed_feature", "lake", {
        "placement": [
            {"type": "minecraft:rarity_filter", "chance": 9}, {"type": "minecraft:count", "count": 2},
        ],
    })
    monkeypatch.setattr(paths, "datapack", lambda label: paths.Resolved(root, paths.LOCAL))
    return "t"


def test_first_ring_distance_matches_the_generator() -> None:
    """闭式解与照着 `generateRingPositions` 抽样的结果一致。"""
    params = {"type": "minecraft:concentric_rings", "distance": 10, "spread": 6, "count": 128}
    rng = random.Random(7)
    sampled = [
        min(4 * 10 + (rng.random() - 0.5) * 25 for _ in range(6)) * 16 for _ in range(20000)
    ]
    found = placement.first_ring_distance(params)
    assert found == pytest.approx(sum(sampled) / len(sampled), rel=0.01)
    assert placement.first_ring_distance({"type": "minecraft:random_spread"}) is None
    assert placement.first_ring_distance({}) is None


def test_excluded_biome_goes_to_the_other_variant(pack: str) -> None:
    """玄武岩三角洲占两成时，要塞是 2/5 × 0.8 + 0.2，不是 2/5。"""
    fractions = {"minecraft:nether_wastes": 0.8, "minecraft:basalt_deltas": 0.2}
    shares = placement.variant_shares(pack, COMPLEXES, fractions)
    assert shares == pytest.approx({FORTRESS: 0.52, BASTION: 0.48})
    assert placement.variant_shares(pack, COMPLEXES, {}) == {}
    assert placement.variant_shares(pack, "minecraft:unknown", fractions) == {}


def _context(monkeypatch, *rows) -> CaseContext:
    maps = SimpleNamespace(
        members_of=lambda name: {
            COMPLEXES: (BASTION, FORTRESS), WELLS: ("minecraft:desert_well",),
        }.get(name, ()),
        members=((COMPLEXES, (BASTION, FORTRESS)),),
        set_for_template=lambda name: COMPLEXES if "bastion" in name else None,
    )
    for module in (structures_module, content_module, mobs_module):
        monkeypatch.setattr(module, "_structure_maps", lambda pack: maps)
    store = SimpleNamespace(
        of=lambda kind, subject: [r for r in rows if (r.stat_type, r.subject) == (kind, subject)],
        of_type=lambda kind: [r for r in rows if r.stat_type == kind],
        pack_versions=lambda: {"t"},
    )
    return CaseContext(store=store)


def _row(kind: str, subject: str, dimension: str, value: dict, biome: str = "", confidence: str = "high") -> SimpleNamespace:
    return SimpleNamespace(
        stat_type=kind, subject=subject, dimension=dimension, value=value, biome=biome,
        scope_level="dimension", condition="", confidence=confidence,
    )


ROWS = (
    _row("structure_density", COMPLEXES, NETHER, {"expected_nearest_distance": 100.0}),
    _row("structure_density", "minecraft:strongholds", "minecraft:overworld",
         {"expected_nearest_distance": 571.0}),
    _row("biome_patch", "", NETHER, {"area_fraction": 0.8}, "minecraft:nether_wastes"),
    _row("biome_patch", "", NETHER, {"area_fraction": 0.2}, "minecraft:basalt_deltas"),
    _row("structure_content", FORTRESS, NETHER, {"spawners_per_start": {"mob_spawner|blaze": 2.0}}),
)


def test_distance_grows_when_only_one_variant_counts(pack: str, monkeypatch) -> None:
    ctx = _context(monkeypatch, *ROWS)
    assert ctx.nearest_distance(COMPLEXES, dimension=NETHER).value == 100.0
    only = ctx.nearest_distance(COMPLEXES, dimension=NETHER, variants={FORTRESS: 1.0})
    assert only.value == pytest.approx(100.0 / math.sqrt(0.52))
    both = ctx.nearest_distance(COMPLEXES, dimension=NETHER, variants={FORTRESS: 1.0, BASTION: 1.0})
    assert both.value == 100.0
    # 堡垒里也只有四分之一带宝藏室：两层机率相乘。
    rare = ctx.nearest_distance(COMPLEXES, dimension=NETHER, variants={BASTION: 0.25})
    assert rare.value == pytest.approx(100.0 / math.sqrt(0.48 * 0.25))


def test_stronghold_distance_ignores_the_measured_neighbour(pack: str, monkeypatch) -> None:
    """实测 571 格是「要塞到要塞」；要的是原点到第一圈里最近一座。"""
    found = _context(monkeypatch, *ROWS).nearest_distance("minecraft:strongholds")
    assert found.value == pytest.approx((27.5 + 25 / 7) * 16)
    assert found.source == "structure_set:concentric_rings"


def test_spawner_and_spawn_table_name_their_variant(pack: str, monkeypatch) -> None:
    rare = _row(
        "structure_content", BASTION, NETHER, {"spawners_per_start": {"mob_spawner|magma_cube": 0.2}}
    )
    ctx = _context(monkeypatch, *ROWS, rare)
    assert ctx.structure_mob_variants("minecraft:blaze", COMPLEXES, "mob_spawner") == {FORTRESS: 1.0}
    assert ctx.structure_mob_variants("minecraft:magma_cube", COMPLEXES, "mob_spawner") == {
        BASTION: 0.2
    }
    treasure = "bastion/treasure/bases/lava_basin"
    index = {
        f"structure:{FORTRESS}": {
            "minecraft:blaze": {"weight": 10.0, "category": "monster"},
            "minecraft:magma_cube": {"weight": 3.0, "category": "monster"},
        },
        f"structure_template:{treasure}": {"minecraft:magma_cube": {"weight": 1.0}},
    }
    monkeypatch.setattr(CaseContext, "_mob_spawn_index", lambda self: index)
    monkeypatch.setattr(
        mobs_module.template_items, "load", lambda label: TemplateItems({BASTION: {treasure: 0.27}}, {})
    )
    # 机率与路程要配对：宝藏室 100% 但难找，要塞 3/13 但就近。
    sure, near = ctx.structure_spawn_routes("minecraft:magma_cube")
    assert (sure.hosts, sure.weight / sure.total, sure.is_spawner) == ({BASTION: 0.27}, 1.0, True)
    assert (near.hosts, near.is_spawner) == ({FORTRESS: 1.0}, False)
    assert near.weight / near.total == pytest.approx(3 / 13)
    assert ctx.structure_spawn_weights("minecraft:magma_cube") == [(COMPLEXES, 1.0, 1.0, "")]
    assert ctx._template_hosts("bastion/never/seen", (BASTION, FORTRESS)) == {BASTION: 1.0}


def test_travel_to_a_variant_is_a_separate_trip() -> None:
    """到要塞与到「随便一处」是两笔路费；同一种只造一次。"""
    ctx = SimpleNamespace(
        pack_version=lambda: "t",
        structure_dimension=lambda name: "minecraft:overworld",
        variant_share=lambda name, variants: 0.25 if len(variants) == 1 else 1.0,
        nearest_distance=lambda name, dimension=None, variants=None: Sourced(
            200.0 if variants else 100.0, "structure_density", ""
        ),
        is_underwater_structure=lambda name: False,
        travel=lambda distance, underground, underwater=False: Sourced(distance, "travel", ""),
    )
    graph = GraphActions(label="t", bundle=ActionBundle(label="t"))
    caps: set[str] = set()
    site = "minecraft:site"
    assert _ensure_capability(ctx, graph, caps, site, route="") == f"capability:{site}"
    for _ in range(2):
        named = _ensure_capability(ctx, graph, caps, site, route="", variants={"minecraft:a": 1.0})
        assert named == f"capability:{site}:a"
    whole = _ensure_capability(
        ctx, graph, caps, site, route="", variants={"minecraft:a": 1.0, "minecraft:b": 1.0}
    )
    assert whole == f"capability:{site}"
    assert graph.bundle.provenance[f"travel:{site}"].value == 100.0
    assert graph.bundle.provenance[f"travel:{site}:a"].value == 200.0
    # 有的机率不同就不是同一趟。
    rare = _ensure_capability(ctx, graph, caps, site, route="", variants={"minecraft:a": 0.27})
    assert rare == f"capability:{site}:a@27%"


def test_rare_feature_distance_comes_from_its_rarity(pack: str, monkeypatch) -> None:
    """一口都没采到、或只采到两口时按稀有度推；采得够多就用实测。"""
    over = "minecraft:overworld"
    land = (
        _row("biome_patch", "", over, {"area_fraction": 0.02}, "minecraft:desert"),
        _row("biome_patch", "", over, {"area_fraction": 0.98}, "minecraft:plains"),
    )
    expected = 0.5 / math.sqrt(0.02 / 1000) * 16
    measured = {"expected_nearest_distance": 6760.0, "source": "feature"}

    def distance(*rows) -> float:
        return _context(monkeypatch, *land, *rows).nearest_distance(WELLS).value

    assert distance() == pytest.approx(expected)
    few = _row("structure_density", WELLS, over, measured, confidence="low")
    assert distance(few) == pytest.approx(expected)
    many = _row("structure_density", WELLS, over, measured, confidence="medium")
    assert distance(many) == 6760.0
    assert placement.rarity_chance(pack, "minecraft:lake") is None
    assert placement.feature_distance(pack, "minecraft:desert_well", {"minecraft:plains": 1.0}) is None


def test_structure_sets_are_listed_from_the_datapack(pack: str) -> None:
    listed = {entry["id"]: entry for entry in placement.structure_sets(pack)}
    assert set(listed) == {COMPLEXES, "minecraft:strongholds"}
    assert listed[COMPLEXES]["structures"] == [FORTRESS, BASTION]
    assert listed[COMPLEXES]["spacing"] == 14
    assert listed["minecraft:strongholds"]["spacing"] is None


def test_doctor_tells_unseen_from_renamed(pack: str) -> None:
    """数据包里还有的集合是「没扫到」；快照完全没有密度行则是没扫结构。"""
    from bingo_grading.cli.commands.misc import _unseen_sets

    def store(*subjects: str) -> SimpleNamespace:
        rows = [SimpleNamespace(subject=name) for name in subjects]
        return SimpleNamespace(of_type=lambda kind: rows)

    assert _unseen_sets(store(COMPLEXES), pack) == {"minecraft:strongholds"}
    assert _unseen_sets(store(COMPLEXES, "minecraft:strongholds"), pack) == frozenset()
    assert _unseen_sets(store(), pack) == frozenset()
