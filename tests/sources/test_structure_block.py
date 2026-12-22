"""结构方块来源的定价：行程按趟补收，第一趟由 `once` 前置付。

纯逻辑用例：`structure_block` 不读统计数据（`per_start` 显式给出、`ctx=None`）。
"""

from __future__ import annotations

import pytest

from bingo_grading import mining_facts, units
from bingo_grading.case.sources import ActionBundle, structure_block


def test_structure_trip_amortises_over_per_start() -> None:
    """一处只有 2 个方块时，拿 5 个要跑 3 趟，行程补收 2 趟。

    第一趟由调用方的 `once` 前置付，`cost` 只含超出的部分。全额摊销会把
    第一趟摊成零头（`trial_chambers` 每处 5387 个蜡铜块 → 铜锭 0.05 TU），
    完全不摊又会宣称「一趟结构能无限出方块」。
    """
    bundle = ActionBundle(label="t")
    one = structure_block(
        bundle,
        None,  # type: ignore[arg-type]
        block="minecraft:no_such_block",
        item="minecraft:test_block",
        structure="minecraft:nowhere",
        batch=2.0,
        action_id="loot_block:test:nowhere",
        per_start=2.0,
        travel_per_trip=10.0,
    )
    over = structure_block(
        bundle,
        None,  # type: ignore[arg-type]
        block="minecraft:no_such_block",
        item="minecraft:test_block",
        structure="minecraft:nowhere",
        batch=5.0,
        action_id="loot_block:test:nowhere",
        per_start=2.0,
        travel_per_trip=10.0,
    )
    assert one is not None and over is not None
    # 未知方块按 dirt 的破坏秒数算；拿 2 个正好一趟，行程为零。
    per_block = mining_facts.break_seconds("dirt") / units.SECONDS_PER_TU
    assert one.cost == pytest.approx(2 * per_block)
    # 拿 5 个 = 2.5 趟，超出一趟的 1.5 趟按 10 TU 补收。
    assert over.cost == pytest.approx(5 * per_block + 1.5 * 10.0)
