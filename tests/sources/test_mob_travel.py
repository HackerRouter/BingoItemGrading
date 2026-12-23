"""刷怪来源的路费与周期：同一处反复刷时路费只付一次。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from bingo_grading import gamedata
from bingo_grading.case.context import Sourced
from bingo_grading.case.sources import ActionBundle, seconds
from bingo_grading.plan import MODE_ONCE, ActionSet, solve
from bingo_grading.plan.whole import whole_choice
from bingo_grading.sources import constructs
from bingo_grading.sources.actions import mobs
from bingo_grading.sources.actions.graph import GraphActions
from bingo_grading.sources.index import SourceRecord

ITEM = "minecraft:ender_pearl"
WALK = 40.0
OVERWORLD = "minecraft:overworld"


def _record() -> SourceRecord:
    return SourceRecord(
        item=ITEM,
        source_type="mob_drop",
        subject="minecraft:enderman",
        route="surface",
        prereq=(),
        biomes=(),
        notes=(),
        cycles=(),
        probabilistic=False,
        probability=None,
        is_reverse=False,
        primary_source_hint=None,
        rule_ref="loot:data/minecraft/loot_table/entities/enderman.json#p0e0",
        family="loot",
        truncated=False,
        stat_subject="minecraft:enderman",
    )


def _graph() -> GraphActions:
    graph = GraphActions(label="t", bundle=ActionBundle(label="t"))
    graph.visit = lambda item, depth: None
    return graph


def _ctx(**extra) -> SimpleNamespace:
    travel = Sourced(WALK, "travel", "走过去")
    base = dict(
        biome_spawn_weights=lambda mob: [("minecraft:plains", 1.0, 1.0, "monster")],
        biome_search_cost=lambda biome: (travel, OVERWORLD),
        structure_spawn_weights=lambda mob: [("minecraft:site", 1.0, 1.0, "monster")],
        structure_dimension=lambda structure: OVERWORLD,
        nearest_distance=lambda structure, dimension=None: Sourced(1.0, "structure_density", ""),
        is_underwater_structure=lambda structure: False,
        travel=lambda distance, underground, underwater=False: travel,
        pack_version=lambda: "test",
    )
    return SimpleNamespace(**(base | extra))


def _whole(graph: GraphActions, need: float) -> float:
    aset = ActionSet("t", tuple(graph.bundle.actions))
    solved = solve(aset, ITEM, need)
    return whole_choice(aset, solved.curves, ITEM, need).cost


@pytest.mark.parametrize(
    "emit",
    [
        lambda rec, ctx, graph: mobs._biome_mob_weighted(rec, ctx, graph, set(), rec.subject, 1.0),
        lambda rec, ctx, graph: mobs._structure_mob_weighted(
            rec, ctx, graph, set(), rec.subject, 1.0
        ),
        lambda rec, ctx, graph: mobs._structure_mob_placed(
            rec, ctx, graph, set(), rec.subject, 1.0
        ),
    ],
    ids=["biome", "structure_pool", "spawner"],
)
def test_camping_pays_travel_once(emit) -> None:
    """蹲在一处刷 12 只，只走过去一次：多要 11 件只多付 11 个刷怪周期。"""
    graph = _graph()
    ctx = _ctx(
        structure_mob_sources=lambda mob: [
            ("minecraft:site", 1.0, "minecraft:site", "mob_spawner")
        ]
    )
    assert emit(_record(), ctx, graph) == 1
    action = next(a for a in graph.bundle.actions if a.item == ITEM)
    assert [r.mode for r in action.requires] == [MODE_ONCE]
    assert _whole(graph, 1.0) == pytest.approx(WALK + action.cost)
    assert _whole(graph, 12.0) == pytest.approx(WALK + 12 * action.cost)


def test_biome_bucket_scoop_pays_travel_once() -> None:
    """去群系里舀美西螈同理，路费不随条数重复。"""
    graph = _graph()
    assert mobs._bucket_mob_weighted(_record(), _ctx(), graph, set(), "minecraft:axolotl") == 1
    scoop = next(a for a in graph.bundle.actions if a.action_id.startswith("scoop_spawn:"))
    assert scoop.cost == pytest.approx(
        seconds(gamedata.NATURAL_SPAWN_SECONDS + gamedata.SCOOP_SECONDS)
    )
    assert ("capability:biome:minecraft:plains", MODE_ONCE) in [
        (r.item, r.mode) for r in scoop.requires
    ]


def test_finite_structure_mobs_pay_travel_per_trip() -> None:
    """结构自带的生物打完就没了：跑几趟付几趟路费，第一趟也不能付两遍。"""
    graph = _graph()
    ctx = _ctx(
        structure_mob_sources=lambda mob: [("minecraft:site", 3.0, "minecraft:site", "entities")]
    )
    assert mobs._structure_mob_placed(_record(), ctx, graph, set(), "minecraft:x", 1.0) == 1
    trip = WALK + 3 * seconds(gamedata.KILL_SECONDS)
    assert _whole(graph, 3.0) == pytest.approx(trip)
    assert _whole(graph, 4.0) == pytest.approx(2 * trip)


def test_spawner_is_priced_per_batch() -> None:
    """原版刷怪笼每批尝试 4 只，不是每 25 秒 1 只。"""
    per_mob = gamedata.SPAWNER_SECONDS_PER_MOB
    assert per_mob == pytest.approx(25.0 / (4 * 2 / 3))
    graph = _graph()
    ctx = _ctx(
        structure_mob_sources=lambda mob: [
            ("minecraft:site", 1.0, "minecraft:site", "mob_spawner")
        ]
    )
    mobs._structure_mob_placed(_record(), ctx, graph, set(), "minecraft:x", 0.5)
    action = next(a for a in graph.bundle.actions if a.item == ITEM)
    assert action.cost == pytest.approx(seconds(max(per_mob, gamedata.KILL_SECONDS)) / 0.5)


def test_end_frame_counts_prefilled_eyes() -> None:
    """12 格框架每格 10% 自带末影之眼，平均补 10.8 个。"""
    portal = next(c for c in constructs.END_CONSTRUCTS if c.id == "end:portal")
    assert dict(portal.inputs)[constructs.ENDER_EYE] == pytest.approx(10.8)
