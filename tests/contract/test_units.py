"""单位、档位与分数映射。"""

from __future__ import annotations

import math

import pytest

from bingo_grading import units


def test_tier_is_short_circuited_to_minus_one() -> None:
    """档位算法已短路（2026-12-13）：边界缺可靠依据，一律返回 -1 表示未定档。

    这条测试是**回归护栏**，防止有人顺手把 `tier_of` 改回按边界分档——
    在档位重定并重新标定锚点之前，输出档位会被读者当成已验证的分级。
    """
    for cost in (0.0, 7.0, 69.99, 70.0, 2099.9, 2100.0, 70_000.0):
        assert units.tier_of(cost) == -1
    assert math.isnan(units.tier_representative(70.0))
    with pytest.raises(units.UnitError):
        units.tier_of(-1.0)


def test_tier_bounds_keep_their_geometric_midpoints() -> None:
    """档位表本身仍是单调的几何分区；短路只发生在 `tier_of` 输出层。"""
    low = [low for low, _ in units.TIER_BOUNDS]
    assert low == sorted(low)
    for index, (lo, hi) in enumerate(units.TIER_BOUNDS, start=1):
        assert units.TIER_REPRESENTATIVE[index] == pytest.approx(math.sqrt(lo * hi))


def test_score_is_monotonic_and_clamped() -> None:
    """每 1 分 = 成本 ×√2，零点在 `SCORE_FLOOR`（0.7 秒）。"""
    assert units.score_from_cost(units.SCORE_FLOOR) == 0
    # 每翻倍涨 2 分（零点 0.7 秒）
    assert units.score_from_cost(1.4) == 2
    assert units.score_from_cost(5.6) == 6
    assert units.score_from_cost(11.2) == 8
    assert units.score_from_cost(1e9) == units.SCORE_MAX
    assert units.score_from_cost(0.07) == units.SCORE_MIN, "比零点还便宜就夹到 0"
    # 单调
    scores = [units.score_from_cost(cost) for cost in (0.7, 1.4, 3.5, 14, 112, 2100)]
    assert scores == sorted(scores)
    # 粒度：0.728 秒与 2.03 秒差约 2.8 倍，必须能分开
    assert units.score_from_cost(2.03) - units.score_from_cost(0.728) >= 3


def test_probability_to_variance() -> None:
    assert units.variance_tier_for_probability(1.0) == "low"
    assert units.variance_tier_for_probability(0.5) == "low"
    assert units.variance_tier_for_probability(0.49) == "medium"
    assert units.variance_tier_for_probability(0.1) == "medium"
    assert units.variance_tier_for_probability(0.05) == "high"
    with pytest.raises(units.UnitError):
        units.variance_tier_for_probability(1.5)


def test_zero_probability_is_valid_and_high_variance() -> None:
    """0 是合法概率（不可能掉落 = 最高方差）；`0.0 < p` 的写法会把它误判为非法。"""
    assert units.variance_tier_for_probability(0.0) == "high"


def test_probability_out_of_range_raises_with_message() -> None:
    with pytest.raises(units.UnitError, match="0–1"):
        units.variance_tier_for_probability(-0.1)
    with pytest.raises(units.UnitError, match="0–1"):
        units.variance_tier_for_probability(1.1)


def test_score_rejects_non_positive_cost() -> None:
    """成本必须为正：0 会让 `log2` 发散，负数无意义。"""
    for cost in (0.0, -1.0):
        with pytest.raises(units.UnitError, match="必须为正"):
            units.score_from_cost(cost)
        with pytest.raises(units.UnitError, match="必须为正"):
            units.score_of_cost(cost)


def test_score_bounds_are_inverse_of_score_from_cost() -> None:
    """`score_bounds` 的区间中点必须落在同一个分数档（直方图与标记线靠它对齐）。"""
    for score in range(1, units.SCORE_MAX):
        low, high = units.score_bounds(score)
        assert low < high
        midpoint = math.sqrt(low * high)
        assert units.score_from_cost(midpoint) == score


def test_score_bounds_are_contiguous() -> None:
    """相邻两档的区间首尾相接，不留缝也不重叠。"""
    for score in range(1, units.SCORE_MAX):
        _, high = units.score_bounds(score)
        low_next, _ = units.score_bounds(score + 1)
        assert high == pytest.approx(low_next)


def test_unknown_named_tiers_raise() -> None:
    with pytest.raises(units.UnitError):
        units.free_coverage("medium_high")
    with pytest.raises(units.UnitError):
        units.variance_penalty("none")


# ---------------------------------------------------------------- 连续分值
# 以下四条对应变异测试暴露的缺口：`score_of_cost` 的**返回值**此前从未被断言，
# 所以把 `* SCORE_STEP` 改成 `/`、把 `cost / SCORE_FLOOR` 改成 `cost * SCORE_FLOOR`
# 都能存活。它画图上的标记线，值错了整张直方图定位会偏移。


def test_score_of_cost_returns_continuous_value() -> None:
    """零点 0 分，每翻倍加 `SCORE_STEP`（2 分）。"""
    floor = units.SCORE_FLOOR
    assert units.score_of_cost(floor) == pytest.approx(0.0)
    assert units.score_of_cost(2 * floor) == pytest.approx(units.SCORE_STEP)
    assert units.score_of_cost(4 * floor) == pytest.approx(2 * units.SCORE_STEP)
    # 除以 SCORE_STEP 会变成「每翻倍加 0.5」，测得出
    doubled = units.score_of_cost(2 * floor) - units.score_of_cost(floor)
    assert doubled == pytest.approx(units.SCORE_STEP)


def test_score_of_cost_agrees_with_score_from_cost_before_clamping() -> None:
    """取整后必须等于 `score_from_cost`：两者是同一套刻度。"""
    for cost in (1.0, 2.0, 5.0, 20.0, 100.0, 1000.0):
        raw = units.score_of_cost(cost)
        if units.SCORE_MIN <= round(raw) <= units.SCORE_MAX:
            assert round(raw) == units.score_from_cost(cost)


def test_score_of_cost_is_not_clamped() -> None:
    """连续值不截断：远超 `SCORE_MAX` 的成本给出更大的值（标记线要用）。"""
    assert units.score_of_cost(1e9) > units.SCORE_MAX


def test_score_of_cost_rejects_zero_and_negative() -> None:
    for cost in (0.0, -1.0):
        with pytest.raises(units.UnitError, match="必须为正"):
            units.score_of_cost(cost)


def test_tier_representative_of_zero_cost_is_nan() -> None:
    """成本 0 → `tier_of(0) == -1` → 代表值是 NaN，不是 0 或抛错。"""
    assert math.isnan(units.tier_representative(0.0))


def test_variance_tier_falls_back_to_the_last_entry() -> None:
    """概率等于最后一档阈值（0.0）时走兜底分支，不越界、不抛错。"""
    assert units.variance_tier_for_probability(0.0) == (
        units.PROBABILITY_TO_VARIANCE[-1][1]
    )
