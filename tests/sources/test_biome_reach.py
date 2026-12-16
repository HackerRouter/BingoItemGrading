"""到达群系的距离：由面积占比与本维度平均群系斑块面积共同决定。"""

from __future__ import annotations

import math

import pytest

from bingo_grading import gamedata, mining, units
from bingo_grading.case.context import CaseContext
from bingo_grading.stats.model import WorldStat, WorldStatStore


def _patch(
    biome: str,
    *,
    fraction: float,
    mean_area: float,
    dimension: str = "minecraft:overworld",
) -> WorldStat:
    return WorldStat(
        pack_version="test",
        scope_level="biome",
        dimension=dimension,
        biome=biome,
        stat_type="biome_patch",
        subject="",
        condition="",
        value={
            "patch_density": 1.0,
            "mean_area": mean_area,
            "area_variance": 0.5,
            "area_fraction": fraction,
            "vertical_condition_prob": 0.5,
        },
        sample_size=16,
        confidence="medium",
    )


def _context(*rows: WorldStat) -> CaseContext:
    store = WorldStatStore()
    for row in rows:
        store.add(row)
    return CaseContext(store=store)


def test_reach_distance_uses_dimension_mean_patch_area() -> None:
    """到达群系用本维度平均群系斑块面积，不是目标群系自己的斑块大小。

    两个群系各占 50%、平均斑块 100/300 格² → A_avg = 1/(0.5/100 + 0.5/300) = 150。
    """
    context = _context(
        _patch("minecraft:forest", fraction=0.5, mean_area=100.0),
        _patch("minecraft:plains", fraction=0.5, mean_area=300.0),
    )
    assert context._dimension_mean_patch_area("minecraft:overworld") == pytest.approx(150.0)

    cost, _ = context.biome_search_cost("minecraft:forest")
    assert cost.value == pytest.approx(
        0.5 * math.sqrt(150.0 / 0.5) * units.TU_PER_BLOCK_RUN
    )
    assert "本维度平均群系斑块 150 格²" in cost.detail


def test_target_patch_size_does_not_change_reach() -> None:
    """本维度平均群系斑块面积相同时，目标群系自己斑块多大不改变到达距离。"""
    baseline = _context(
        _patch("minecraft:forest", fraction=0.5, mean_area=100.0),
        _patch("minecraft:plains", fraction=0.5, mean_area=300.0),
    )
    # 调整另一群系的斑块面积，使 A_avg 同样是 150
    plains_mean = 0.5 / (1.0 / 150.0 - 0.5 / 1000.0)
    variant = _context(
        _patch("minecraft:forest", fraction=0.5, mean_area=1000.0),
        _patch("minecraft:plains", fraction=0.5, mean_area=plains_mean),
    )
    assert variant._dimension_mean_patch_area("minecraft:overworld") == pytest.approx(150.0)
    base_cost, _ = baseline.biome_search_cost("minecraft:forest")
    var_cost, _ = variant.biome_search_cost("minecraft:forest")
    assert var_cost.value == pytest.approx(base_cost.value)


def test_reach_distance_falls_back_to_one_chunk_area() -> None:
    """本维度平均斑块面积算不出时退回 256 格²，不把距离判成 0。"""
    legacy = _context(_patch("minecraft:forest", fraction=0.1, mean_area=0.0))
    cost, _ = legacy.biome_search_cost("minecraft:forest")
    assert cost.value == pytest.approx(
        0.5 * math.sqrt(256.0 / 0.1) * units.TU_PER_BLOCK_RUN
    )


def test_reach_distance_unknown_biome_is_none() -> None:
    context = _context(_patch("minecraft:forest", fraction=0.1, mean_area=256.0))
    assert context.biome_search_cost("minecraft:desert") is None


def _underground_context(
    *,
    share: float = 0.06,
    mean_y: float = -24.5,
    dimension_patches: bool = False,
) -> CaseContext:
    spawn = WorldStat(
        pack_version="test",
        scope_level="dimension",
        dimension="minecraft:overworld",
        biome="",
        stat_type="spawn_distribution",
        subject="",
        condition="",
        value={
            "biome_weights": {"minecraft:plains": 1.0},
            "underground_biome_weights": {"minecraft:lush_caves": share},
        },
        sample_size=100,
        confidence="high",
    )
    profile = WorldStat(
        pack_version="test",
        scope_level="biome",
        dimension="minecraft:overworld",
        biome="minecraft:lush_caves",
        stat_type="biome_profile",
        subject="",
        condition="",
        value={
            "mean_y": mean_y,
            "median_y": mean_y,
            "sections": {"-32": {"y_range": [-32, -17], "blocks": 100}},
        },
        sample_size=400,
        confidence="medium",
    )
    rows = [spawn, profile]
    if dimension_patches:
        rows.extend(
            [
                _patch("minecraft:forest", fraction=0.5, mean_area=100.0),
                _patch("minecraft:plains", fraction=0.5, mean_area=300.0),
            ]
        )
    return _context(*rows)


def test_underground_biome_adds_descent_cost() -> None:
    """地下群系 = 水平找斑块 + 从地表打洞到它的重心高度。"""
    context = _underground_context(share=0.06, mean_y=-24.5)
    found = context.biome_search_cost("minecraft:lush_caves")
    assert found is not None
    cost, dimension = found
    assert dimension == "minecraft:overworld"

    horizontal_distance = 0.5 * math.sqrt(256.0 / 0.06)
    horizontal = horizontal_distance * units.TU_PER_BLOCK_RUN
    top = mining.surface_y_for("minecraft:overworld")
    descent = mining.descend_cost(float(top) - (-24.5), surface_y=top)
    assert descent > 0
    assert cost.value == pytest.approx(horizontal + descent)
    assert "打洞到 y-24" in cost.detail
    assert "biome_profile:depth" in cost.source


def test_underground_biome_can_skip_descent() -> None:
    """`mining()` 的 estimate 已含竖井时只收水平段，不重复收打洞。"""
    context = _underground_context(share=0.06, mean_y=-24.5)
    found = context.biome_search_cost("minecraft:lush_caves", include_descent=False)
    assert found is not None
    cost, _ = found
    assert cost.value == pytest.approx(0.5 * math.sqrt(256.0 / 0.06) * units.TU_PER_BLOCK_RUN)
    assert "打洞" not in cost.detail


def test_underground_biome_without_profile_does_not_fabricate_depth() -> None:
    """缺群系纵段数据时只算水平段，并明说没计打洞。"""
    spawn = WorldStat(
        pack_version="test",
        scope_level="dimension",
        dimension="minecraft:overworld",
        biome="",
        stat_type="spawn_distribution",
        subject="",
        condition="",
        value={
            "biome_weights": {"minecraft:plains": 1.0},
            "underground_biome_weights": {"minecraft:lush_caves": 0.06},
        },
        sample_size=100,
        confidence="high",
    )
    context = _context(spawn)
    found = context.biome_search_cost("minecraft:lush_caves")
    assert found is not None
    cost, _ = found
    assert cost.value == pytest.approx(0.5 * math.sqrt(256.0 / 0.06) * units.TU_PER_BLOCK_RUN)
    assert "未计打洞" in cost.detail


def test_underground_biome_uses_dimension_patch_scale() -> None:
    """地下群系的水平段也用本维度平均群系斑块面积（A_avg=150），不写死 256。"""
    context = _underground_context(share=0.06, dimension_patches=True)
    found = context.biome_search_cost("minecraft:lush_caves", include_descent=False)
    assert found is not None
    assert found[0].value == pytest.approx(
        0.5 * math.sqrt(150.0 / 0.06) * units.TU_PER_BLOCK_RUN
    )
    assert "本维度平均群系斑块 150 格²" in found[0].detail


def test_ground_biome_keeps_patch_formula() -> None:
    """地表群系走 biome_patch：面积占比 + 本维度平均群系斑块面积，不被打洞分支截走。"""
    context = _context(
        _patch("minecraft:forest", fraction=0.5, mean_area=100.0),
        _patch("minecraft:plains", fraction=0.5, mean_area=300.0),
    )
    found = context.biome_search_cost("minecraft:forest")
    assert found is not None
    assert found[0].value == pytest.approx(
        0.5 * math.sqrt(150.0 / 0.5) * units.TU_PER_BLOCK_RUN
    )
    assert "打洞" not in found[0].detail
    assert gamedata.UNDERGROUND_BIOME_SHARE > 0


def _ore(
    biome: str,
    subject: str,
    *,
    density: float,
    equivalent: float = 500.0,
    reliable: bool = True,
) -> WorldStat:
    return WorldStat(
        pack_version="test",
        scope_level="biome",
        dimension="minecraft:overworld",
        biome=biome,
        stat_type="ore_density",
        subject=subject,
        condition="",
        value={
            "per_chunk_density": density,
            "equivalent_chunks": equivalent,
            "total_blocks": max(1, int(density * equivalent)),
            "reliable": reliable,
        },
        sample_size=int(equivalent * 256),
        confidence="medium",
    )


def test_biome_specific_ores_derived_and_skips_unreliable_noise() -> None:
    """最高群系密度 ÷ 中位数 ≥ 2.5 才判群系特异；不可靠群系的大值不能算进来。"""
    rows: list[WorldStat] = []
    for biome, density in [
        ("b1", 10.0),
        ("b2", 11.0),
        ("b3", 12.0),
        ("b4", 13.0),
        ("b5", 40.0),
    ]:
        rows.append(_ore(biome, "minecraft:copper_ore", density=density))
    # 噪声：unreliable 群系密度 500，不应把普通矿抬成「群系特异」
    for biome, density in [
        ("b1", 10.0),
        ("b2", 11.0),
        ("b3", 12.0),
        ("b4", 13.0),
        ("b5", 14.0),
    ]:
        rows.append(_ore(biome, "minecraft:iron_ore", density=density))
    rows.append(
        _ore("noisy", "minecraft:iron_ore", density=500.0, equivalent=3.0, reliable=False)
    )
    context = _context(*rows)
    assert context.biome_specific_ores() == frozenset({"minecraft:copper_ore"})


def _block(
    biome: str,
    subject: str,
    *,
    density: float,
    equivalent: float = 500.0,
    total_blocks: int | None = None,
    reliable: bool = True,
) -> WorldStat:
    count = max(1, int(density * equivalent)) if total_blocks is None else total_blocks
    return WorldStat(
        pack_version="test",
        scope_level="biome",
        dimension="minecraft:overworld",
        biome=biome,
        stat_type="block_density",
        subject=subject,
        condition="",
        value={
            "per_chunk_density": density,
            "equivalent_chunks": equivalent,
            "total_blocks": count,
            "reliable": reliable,
            "by_section": {
                "0": {"y_range": [0, 15], "count": count, "per_chunk": density}
            },
        },
        sample_size=int(equivalent * 256),
        confidence="medium",
    )


def test_biome_specific_blocks_derived_for_wood_and_excludes_common() -> None:
    """非矿石群系特产：木头/单群系方块算特产，石头不算，零星小样本忽略。"""
    context = _context(
        _block("minecraft:forest", "minecraft:oak_log", density=20.0),
        _block("minecraft:plains", "minecraft:oak_log", density=1.0),
        # 沙漠只数到 5 块，低于 MIN_DENSITY_BLOCKS，不参与中位数。
        _block("minecraft:desert", "minecraft:oak_log", density=0.001, total_blocks=5),
        _block("minecraft:forest", "minecraft:stone", density=10.0),
        _block("minecraft:plains", "minecraft:stone", density=11.0),
        _block("minecraft:mushroom_fields", "minecraft:mycelium", density=120.0),
    )
    assert context.biome_specific_blocks() == frozenset(
        {"minecraft:oak_log", "minecraft:mycelium"}
    )


def test_mining_biome_choice_requires_biome_specific_block() -> None:
    """非矿石方块同样是特产才允许挑群系；普通方块只按就地挖合并密度。"""
    context = _context(
        _block("minecraft:forest", "minecraft:oak_log", density=20.0),
        _block("minecraft:plains", "minecraft:oak_log", density=1.0),
        _block("minecraft:forest", "minecraft:stone", density=10.0),
        _block("minecraft:plains", "minecraft:stone", density=11.0),
    )
    wood, _ = context.mining("minecraft:oak_log")
    assert wood is not None and wood.biome == "minecraft:forest"
    stone, _ = context.mining("minecraft:stone")
    assert stone is not None and stone.biome == ""


def test_water_search_uses_dimension_mean_patch_area() -> None:
    """找水与到达群系同口径：尺度用本维度平均群系斑块面积，不用目标群系自己的。"""
    context = _context(
        _patch("minecraft:forest", fraction=0.5, mean_area=100.0),
        _patch("minecraft:plains", fraction=0.5, mean_area=300.0),
        _patch("minecraft:river", fraction=0.1, mean_area=50.0),
    )
    avg = context._dimension_mean_patch_area("minecraft:overworld")
    assert avg is not None
    found, biome = context.water_search_cost(("river",))
    assert biome == "minecraft:river"
    assert found.value == pytest.approx(
        0.5 * math.sqrt(avg / 0.1) * units.TU_PER_BLOCK_RUN
    )
    assert "本维度平均群系斑块" in found.detail
