"""事实扰动单调（TODO §5.1）：把输入事实往「更便宜」方向推，代价不得上升。

方向说明：更密（密度翻倍）、更近（结构最近距离 / spacing 减半）都只能让代价
**不升**。TODO §5.1 表里的「成本不降 / 行程不降」按模型含义应为「不升」——
若允许「不降」（可以更贵）就失去了判据意义。

覆盖的模型入口（全部用合成统计行构造，无真实数据依赖）：

- `surface_block_parts` / `cave_block_parts`（地表 / 洞穴暴露）
- `mining`（矿道，`block_density` 行合并）
- `block_search_cost`（二维搜索）
- `nearest_distance` + `travel`（到达结构的行程）
"""

from __future__ import annotations

import pytest

from bingo_grading.case.context import CaseContext
from bingo_grading.stats.model import WorldStat, WorldStatStore

OVERWORLD = "minecraft:overworld"


def _stat(stat_type: str, subject: str, value: dict) -> WorldStat:
    return WorldStat(
        pack_version="test",
        scope_level="dimension",
        dimension=OVERWORLD,
        biome="",
        stat_type=stat_type,
        subject=subject,
        condition="",
        value=value,
        sample_size=100,
        confidence="high",
    )


def _context(*rows: WorldStat) -> CaseContext:
    store = WorldStatStore()
    for row in rows:
        store.add(row)
    return CaseContext(store=store)


def _density_row(block: str, density: float, *, total_blocks: int = 1000) -> WorldStat:
    return _stat(
        "block_density",
        block,
        {
            "per_chunk_density": density,
            "equivalent_chunks": 100.0,
            "chunks": 100,
            "total_blocks": total_blocks,
            "by_section": {
                "48": {
                    "y_range": [48, 63],
                    "count": density * 100.0,
                    "per_chunk": density,
                }
            },
        },
    )


def _exposure_row(block: str, density: float) -> WorldStat:
    return _stat(
        "block_exposure",
        block,
        {
            "per_chunk_density": density,
            "sky_air_share": 0.25,
            "cave_air_share": 0.25,
            "water_share": 0.25,
            "buried_share": 0.25,
        },
    )


def _structure_row(structure: str, distance: float, spacing: float) -> WorldStat:
    return _stat(
        "structure_density",
        structure,
        {"expected_nearest_distance": distance, "spacing": spacing},
    )


def test_surface_and_cave_cost_are_non_increasing_in_density() -> None:
    """方块密度翻倍：地表与洞穴的每块成本、到达成本都不升。"""
    block = "minecraft:sand"
    sparse = _context(_density_row(block, 10.0), _exposure_row(block, 10.0))
    dense = _context(_density_row(block, 20.0), _exposure_row(block, 20.0))

    sparse_surface = sparse.surface_block_parts(block)
    dense_surface = dense.surface_block_parts(block)
    assert sparse_surface is not None and dense_surface is not None
    assert dense_surface[0].value <= sparse_surface[0].value
    assert dense_surface[1].value <= sparse_surface[1].value

    sparse_cave = sparse.cave_block_parts(block)
    dense_cave = dense.cave_block_parts(block)
    assert sparse_cave is not None and dense_cave is not None
    assert dense_cave[0].value <= sparse_cave[0].value
    assert dense_cave[1].value <= sparse_cave[1].value


def test_mining_cost_is_non_increasing_in_density() -> None:
    """矿道的「挖穿岩层」成本随密度翻倍不升（竖井是到达成本，单独看也不升）。"""
    block = "minecraft:sand"
    sparse = _context(_density_row(block, 10.0))
    dense = _context(_density_row(block, 20.0))

    sparse_estimate, sparse_sourced = sparse.mining(block)
    dense_estimate, dense_sourced = dense.mining(block)
    assert sparse_estimate is not None and dense_estimate is not None
    assert sparse_sourced is not None and dense_sourced is not None
    assert dense_sourced.value <= sparse_sourced.value
    assert dense_estimate.best is not None and sparse_estimate.best is not None
    assert dense_estimate.best.tunnel_tu <= sparse_estimate.best.tunnel_tu


def test_block_search_cost_is_non_increasing_in_density() -> None:
    """二维搜索的走到最近一处成本随密度翻倍不升。"""
    block = "minecraft:bee_nest"
    sparse = _context(_density_row(block, 0.0048))
    dense = _context(_density_row(block, 0.0096))
    sparse_found = sparse.block_search_cost(block)
    dense_found = dense.block_search_cost(block)
    assert sparse_found is not None and dense_found is not None
    assert dense_found[0].value <= sparse_found[0].value


def test_structure_distance_and_travel_are_non_increasing() -> None:
    """结构更密（spacing 减半、最近距离减半）⇒ 到达距离与行程成本不升。"""
    structure = "minecraft:villages"
    far = _context(_structure_row(structure, 200.0, 25.0))
    near = _context(_structure_row(structure, 100.0, 12.5))

    far_found = far.nearest_distance(structure)
    near_found = near.nearest_distance(structure)
    assert far_found is not None and near_found is not None
    assert far_found.value == pytest.approx(200.0)
    assert near_found.value == pytest.approx(100.0)

    assert (
        near.travel(near_found.value, underground=False).value
        <= far.travel(far_found.value, underground=False).value
    )
    assert (
        near.travel(near_found.value, underground=True).value
        <= far.travel(far_found.value, underground=True).value
    )
