"""结构变体之间怎么平均：没有就是 0，按出现次数加权，不跨维度混用。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from bingo_grading import gamedata, structure_spawners
from bingo_grading.case.context import CaseContext, Sourced
from bingo_grading.case.context import content as content_module
from bingo_grading.case.context import structures as structures_module
from bingo_grading.case.sources import ActionBundle, seconds
from bingo_grading.plan.actions import MODE_PER_USE
from bingo_grading.sources.actions import loot
from bingo_grading.sources.actions import structures as batches
from bingo_grading.sources.actions.graph import GraphActions
from bingo_grading.sources.knowledge import StructureMaps
from bingo_grading.stats.model import WorldStat, WorldStatStore

OVERWORLD = "minecraft:overworld"
NETHER = "minecraft:the_nether"
SITES = "minecraft:sites"
PLAIN, RARE, FAR = "minecraft:site_plain", "minecraft:site_rare", "minecraft:site_far"
MAPS = StructureMaps(
    loot_prefixes=(("chests/site", SITES), ("chests/simple_dungeon", "minecraft:rooms")),
    members=((SITES, (PLAIN, RARE, FAR)),),
)


@pytest.fixture(autouse=True)
def _maps(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (structures_module, content_module):
        monkeypatch.setattr(module, "_structure_maps", lambda pack: MAPS)


def _row(stat_type: str, subject: str, value: dict, *, dimension: str = OVERWORLD) -> WorldStat:
    return WorldStat(
        pack_version="test",
        scope_level="dimension",
        dimension=dimension,
        biome="",
        stat_type=stat_type,
        subject=subject,
        condition="source=measured" if stat_type == "structure_content" else "",
        value=value,
        sample_size=10,
        confidence="high",
        derived_from=(),
        provenance="",
        note="",
    )


def _ctx(*contents: tuple[str, dict, str]) -> CaseContext:
    store = WorldStatStore()
    store.add(_row("structure_density", SITES, {"expected_nearest_distance": 100.0}))
    for subject, value, dimension in contents:
        store.add(
            _row("structure_content", subject, {"source": "measured"} | value, dimension=dimension)
        )
    return CaseContext(store=store)


def test_table_missing_from_a_variant_counts_as_zero() -> None:
    """平原民居的箱子只在平原村庄有：不能在每一趟里都算满。"""
    ctx = _ctx(
        (PLAIN, {"starts": 10, "loot_tables": {"minecraft:chests/site_a": 2.0}}, OVERWORLD),
        (RARE, {"starts": 10, "loot_tables": {"minecraft:chests/site_b": 4.0}}, OVERWORLD),
    )
    assert ctx.loot_tables_per_site(SITES, "minecraft:chests/site_a").value == pytest.approx(1.0)
    assert ctx.loot_tables_per_site(SITES, "minecraft:chests/site_b").value == pytest.approx(2.0)


def test_variants_are_weighted_by_observed_starts() -> None:
    """99 处普通、1 处稀有：平均值跟着普通那种走。"""
    ctx = _ctx(
        (PLAIN, {"starts": 99, "containers": 5.0}, OVERWORLD),
        (RARE, {"starts": 1, "containers": 105.0}, OVERWORLD),
    )
    assert ctx.containers_per_site(SITES).value == pytest.approx(6.0)


def test_unknown_starts_fall_back_to_equal_weight() -> None:
    ctx = _ctx(
        (PLAIN, {"starts": 99, "containers": 5.0}, OVERWORLD),
        (RARE, {"containers": 7.0}, OVERWORLD),
    )
    assert ctx.containers_per_site(SITES).value == pytest.approx(6.0)


def test_subtable_does_not_get_the_whole_container_count() -> None:
    """结构自己的表都数到了、唯独没有这张：它不是这里的容器，不能按总数入账。"""
    known = _ctx(
        (
            PLAIN,
            {"starts": 5, "containers": 99.0, "loot_tables": {"minecraft:chests/site_a": 3.0}},
            OVERWORLD,
        )
    )
    assert known.table_count(SITES, "minecraft:chests/site_a").value == pytest.approx(3.0)
    assert known.table_count(SITES, "minecraft:chests/site_a_common") is None
    # 只数到别的结构的表（矿道被记成地牢表）：容器总数仍然可信。
    mislabelled = _ctx(
        (
            PLAIN,
            {
                "starts": 5,
                "containers": 7.0,
                "loot_tables": {"minecraft:chests/simple_dungeon": 7.0},
            },
            OVERWORLD,
        )
    )
    assert mislabelled.table_count(SITES, "minecraft:chests/site_a").value == pytest.approx(7.0)


def test_blocks_from_another_dimension_are_not_offered() -> None:
    """下界那种废弃传送门的石英，不能按走到主世界那座来计价。"""
    ctx = _ctx(
        (PLAIN, {"starts": 5, "blocks_per_start": {"minecraft:obsidian": 4.0}}, OVERWORLD),
        (FAR, {"starts": 5, "blocks_per_start": {"minecraft:nether_quartz_ore": 9.0}}, NETHER),
    )
    assert ctx.structure_block_sources("minecraft:nether_quartz_ore") == []
    ((_, amount, _),) = ctx.structure_block_sources("minecraft:obsidian")
    assert amount == pytest.approx(4.0)


def test_block_in_one_variant_is_averaged_over_all() -> None:
    ctx = _ctx(
        (PLAIN, {"starts": 5, "blocks_per_start": {"minecraft:hay_block": 6.0}}, OVERWORLD),
        (RARE, {"starts": 5, "blocks_per_start": {"minecraft:cobblestone": 1.0}}, OVERWORLD),
    )
    ((_, amount, _),) = ctx.structure_block_sources("minecraft:hay_block")
    assert amount == pytest.approx(3.0)


# ---------------------------------------------------------------- 宝库


def _vault_actions(vaults: float, spawners: float, monkeypatch) -> dict:
    monkeypatch.setattr(
        structure_spawners, "trial_eject_profile", lambda pack, tier, table: (6.0, 0.5)
    )
    graph = GraphActions(label="t", bundle=ActionBundle(label="t"))
    graph.visit = lambda item, depth: None
    ctx = SimpleNamespace(
        pack_version=lambda: "test",
        trial_spawners_per_site=lambda structure: spawners,
        structure_dimension=lambda structure: OVERWORLD,
        loot_tables_per_site=lambda structure, table, dimension=None: Sourced(vaults, "", ""),
    )
    tables = {
        name: {"expected": {"minecraft:trident": 0.1, "minecraft:ominous_bottle": 0.2}}
        for name in batches.VAULTS
    }
    batches._vaults(ctx, graph, "minecraft:trial_chambers", tables, (), 100.0)
    return {action.action_id: action for action in graph.bundle.actions}


def test_vault_loot_pays_for_its_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """开 3 个宝库要 3 把钥匙，每把平均清 2 个刷怪笼、每个 6 只。"""
    action = _vault_actions(3.0, 20.0, monkeypatch)["loot:trial_chambers:reward"]
    fights = 3.0 / 0.5 * 6.0 * max(gamedata.KILL_SECONDS, gamedata.TRIAL_SPAWNER_WAIT_SECONDS)
    assert action.cost == pytest.approx(100.0 + seconds(fights + 3.0 * gamedata.CHEST_SECONDS))
    assert action.yields["minecraft:trident"] == pytest.approx(0.3)


def test_vaults_opened_are_capped_by_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    action = _vault_actions(3.0, 2.0, monkeypatch)["loot:trial_chambers:reward"]
    assert action.yields["minecraft:trident"] == pytest.approx(0.1)


def test_ominous_vault_consumes_a_bottle(monkeypatch: pytest.MonkeyPatch) -> None:
    """不祥那趟要先喝一瓶不祥之瓶；开出来的瓶子不能当自己的前置。"""
    actions = _vault_actions(3.0, 20.0, monkeypatch)
    for name in ("reward_ominous", "ominous_trial_key"):
        action = actions[f"loot:trial_chambers:{name}"]
        assert [(r.item, r.mode) for r in action.requires] == [
            ("minecraft:ominous_bottle", MODE_PER_USE)
        ]
        assert "minecraft:ominous_bottle" not in action.yields


# ---------------------------------------------------------------- 考古与陶罐


@pytest.mark.parametrize(
    ("subject", "needs_brush"),
    [("minecraft:archaeology/site", True), ("minecraft:pots/site/corridor", False)],
)
def test_only_suspicious_blocks_need_a_brush(subject: str, needs_brush: bool) -> None:
    """陶罐与可疑方块归在同一类来源，但陶罐是打碎的。每处 2 个、每个出 0.25 条：跑两处。"""
    graph = GraphActions(label="t", bundle=ActionBundle(label="t"))
    graph.visit = lambda item, depth: None
    travel = Sourced(40.0, "travel", "")
    ctx = SimpleNamespace(
        pack_version=lambda: "t",
        structure_dimension=lambda structure: OVERWORLD,
        nearest_distance=lambda structure, dimension=None: Sourced(1.0, "structure_density", ""),
        is_underwater_structure=lambda structure: False,
        travel=lambda distance, underground, underwater=False: travel,
        loot_per_chest_all=lambda table, dimension=None: ({"minecraft:brick": 0.25}, ""),
        loot_tables_per_site=lambda structure, table, dimension=None: Sourced(2.0, "", ""),
        loot_cv=lambda table, item, dimension=None: 0.0,
    )
    record = SimpleNamespace(
        subject=subject, item="minecraft:brick", structure_set="minecraft:site", route="surface"
    )
    action = loot._suspicious(record, ctx, graph, "test", set())
    assert (loot.BRUSH in action.requirement_items()) is needs_brush
    each = gamedata.SUSPICIOUS_SECONDS if needs_brush else gamedata.POT_SECONDS
    assert action.cost == pytest.approx(seconds(each) / 0.25 + 40.0)
