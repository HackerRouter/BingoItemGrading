"""单位、档位与分数映射。

本文件只管**换算与评分口径**：TU 的定义、以维度入口为锚的细档表、档位系数、
诊断用的连续分数刻度。游戏数据不在这里——方块破坏与熔炼时长、移动倍率、
模型规模、世界事实全部在 `gamedata.py`（那份文件按主题分区）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# **1 TU = 1 秒**。TU 就是秒，不再存第二个“1 TU 等于 7 秒”的换算。
# 移动、挖掘、交互的秒数直接就是成本，日志里的 TU 数字不用心算。
SECONDS_PER_TU = 1.0

# 1 TU 对应的地表直线跑图格数 = 1 秒 × 疾跑速度。
# 实测疾跑 5.612 格/秒（`gamedata.SPRINT_BLOCKS_PER_SECOND`），所以 1 秒跑 5.612 格。
# `tests/test_gamedata.py` 钉住了这个派生关系。
#
# 原先是 100（÷7 秒 = 14.3 格/秒），比疾跑快 2.55 倍，也快过速度 II 药水。
#
# **不再加地形折减**：距离本身取的是「最近结构的直线距离」，实际要绕路、跳障碍，
# 已经偏乐观；而铺路、坐船、跑跳又比纯疾跑快。两个方向相反，取纯疾跑是中性的。
RUN_BLOCKS_PER_TU = 5.612

# 奔跑时 1 格所需的 TU（= 秒）。
TU_PER_BLOCK_RUN = 1.0 / RUN_BLOCKS_PER_TU

# 细档的档距：每上一档成本 ×2。
TIER_RATIO = 2.0
# 下界入口以下的细档（主世界梯度）。8 档按 G_N / 2^k 切分：
# 前 4 档为 D（< G_N/16），接着 2 档为 C（[G_N/16, G_N/4)），后 2 档为 B（[G_N/4, G_N)）。
OVERWORLD_TIER_COUNT = 8
# 末地入口以上的细档：4 道切点（2/4/8/16 倍 G_E）分成 5 档，最高档开放到无穷。
END_TIER_COUNT = 5

# `free_coverage` 三档系数。
FREE_COVERAGE: dict[str, float] = {"low": 0.2, "medium": 0.5, "high": 0.8}

# `variance_penalty` 三档系数。
#
# **退路，不是主路径**（2026-11-22 起）：方差维度已由 `plan` 的二阶矩算出来，
# 评分走 `max(cost_score, tail_score)`（见 `grade.row_of`）。这三档是拍的系数，
# 只在拿不到方差（来源没有 `yield_cv`）时才会用到，用它必须在报告里标 `calibration`。
# 当前生产代码没有调用者，保留是为了「没有二阶矩的旧数据」还有据可依。
VARIANCE_PENALTY: dict[str, float] = {"low": 1.0, "medium": 1.2, "high": 1.5}

# 概率 → 方差档位。按概率从高到低匹配，第一项命中即返回。
PROBABILITY_TO_VARIANCE: tuple[tuple[float, str], ...] = (
    (0.5, "low"),
    (0.1, "medium"),
    (0.0, "high"),
)

# 分数区间上下界。
#
# 以前是 0–20 且**每 1 分翻倍**，实测全库只用到 0–11 档：同是「几秒内」的
# 东西全挤在 0 档（占 36%），0.5 秒和 1.4 秒差 3 倍也分不开。直方图上看不出结构。
# 现在每 1 分 = 成本 ×√2（即「每 2 分翻倍」），同一批数据摊到 0–29 档。
SCORE_MIN = 0
SCORE_MAX = 30

# 分数的零点：`SCORE_FLOOR` 秒记 0 分。
#
# 它**不参与成本计算**，只决定 0 分档覆盖多宽。取 0.7 秒（旧口径 0.1 TU），
# 让「顺手拿」的量级落在 0 分。
SCORE_FLOOR = 0.7
# 每 1 分对应几个倍频程的倒数：2.0 → 每分 ×√2。
SCORE_STEP = 2.0


class UnitError(ValueError):
    """档位名或数值不合法。"""


@dataclass(frozen=True)
class TierBand:
    """细档区间：`[low, high)`，以及它合并成的 SABCD 分级。"""

    tier: int
    band: str
    low: float
    high: float


@dataclass(frozen=True)
class TierScale:
    """由两道维度入口成本锚定的细档表。

    维度入口成本由调用方从当前动作图按整次调用口径解出（需求 1 件），
    本类只负责换算；因此模型修正改变入口成本时，档位边界会跟着变。

    - 主世界（`< nether_gate`）：8 档，按 `nether_gate / 2^k` 切分；
    - 下界（`[nether_gate, end_gate)`）：按 `nether_gate × 2^k` 切分，
      不足整倍的一段并到 `end_gate`；
    - 末地（`>= end_gate`）：从 `end_gate` 起按 ×2 切 5 档，最高档开放。
    """

    nether_gate: float
    end_gate: float
    entries: tuple[TierBand, ...]

    @property
    def tier_count(self) -> int:
        return len(self.entries)

    @classmethod
    def from_gates(cls, nether_gate: float, end_gate: float) -> "TierScale":
        for name, value in (("下界", nether_gate), ("末地", end_gate)):
            if (
                not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise UnitError(f"{name}入口成本必须为正的有限数：{value}")
        if nether_gate >= end_gate:
            raise UnitError(
                f"末地入口成本必须高于下界入口：{nether_gate} >= {end_gate}"
            )
        entries: list[TierBand] = []
        previous = 0.0
        # 主世界：8 档，边界 G_N/128 ... G_N/2，最后一档上界 G_N。
        for index in range(OVERWORLD_TIER_COUNT):
            high = (
                nether_gate
                if index == OVERWORLD_TIER_COUNT - 1
                else nether_gate / (TIER_RATIO ** (OVERWORLD_TIER_COUNT - 1 - index))
            )
            tier = len(entries) + 1
            if index < OVERWORLD_TIER_COUNT // 2:
                band = "D"
            elif index < 3 * OVERWORLD_TIER_COUNT // 4:
                band = "C"
            else:
                band = "B"
            entries.append(TierBand(tier, band, previous, high))
            previous = high
        # 下界：G_N × 2^k 直到 G_E，最后一档上界就是 G_E。
        highs: list[float] = []
        step = nether_gate * TIER_RATIO
        while step < end_gate:
            highs.append(step)
            step *= TIER_RATIO
        highs.append(end_gate)
        for high in highs:
            tier = len(entries) + 1
            entries.append(TierBand(tier, "A", previous, high))
            previous = high
        # 末地：从 G_E 起按 ×2 切 5 档，最高档开放。
        for index in range(END_TIER_COUNT):
            high = (
                end_gate * (TIER_RATIO ** (index + 1))
                if index < END_TIER_COUNT - 1
                else math.inf
            )
            tier = len(entries) + 1
            entries.append(TierBand(tier, "S", previous, high))
            previous = high
        return cls(
            nether_gate=float(nether_gate),
            end_gate=float(end_gate),
            entries=tuple(entries),
        )

    def tier_of(self, cost: float) -> int:
        """成本落在第几个细档（从 1 开始）。"""
        if not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost <= 0:
            raise UnitError(f"代价必须为正：{cost}")
        for entry in self.entries:
            if cost < entry.high:
                return entry.tier
        return self.entries[-1].tier

    def band_of_tier(self, tier: int) -> str:
        """细档号 → SABCD 分级。"""
        if not 1 <= tier <= len(self.entries):
            raise UnitError(f"档位越界：{tier} 不在 1–{len(self.entries)}")
        return self.entries[tier - 1].band

    def band_of(self, cost: float) -> str:
        """成本 → SABCD 分级。"""
        return self.band_of_tier(self.tier_of(cost))

    def bounds_of_tier(self, tier: int) -> tuple[float, float]:
        """细档的 `[low, high)` 成本区间；最高档 `high` 为 `inf`。"""
        if not 1 <= tier <= len(self.entries):
            raise UnitError(f"档位越界：{tier} 不在 1–{len(self.entries)}")
        entry = self.entries[tier - 1]
        return entry.low, entry.high


def free_coverage(name: str) -> float:
    try:
        return FREE_COVERAGE[name]
    except KeyError:
        raise UnitError(
            f"free_coverage 档位 {name!r} 不在三档内：{sorted(FREE_COVERAGE)}"
        ) from None


def variance_penalty(name: str) -> float:
    try:
        return VARIANCE_PENALTY[name]
    except KeyError:
        raise UnitError(
            f"variance_penalty 档位 {name!r} 不在三档内：{sorted(VARIANCE_PENALTY)}"
        ) from None


def variance_tier_for_probability(probability: float) -> str:
    """概率映射到方差档位。映射规则见 ADR 0009。"""
    if not 0.0 <= probability <= 1.0:
        raise UnitError(f"概率必须在 0–1 之间：{probability}")
    for threshold, tier in PROBABILITY_TO_VARIANCE:
        if probability >= threshold:
            return tier
    return PROBABILITY_TO_VARIANCE[-1][1]


def score_from_cost(cost: float) -> int:
    """代价（TU）→ 0–30 诊断分数：每 1 分 = 成本 ×√2。

    零点在 `SCORE_FLOOR`（0.7 秒）：比它更便宜的夹到 0 分。定级用 `TierScale`，
    这个分数只用于快速看成本量级。
    """
    if cost <= 0:
        raise UnitError(f"代价必须为正：{cost}")
    raw = round(math.log2(cost / SCORE_FLOOR) * SCORE_STEP)
    return max(SCORE_MIN, min(SCORE_MAX, raw))


def score_bounds(score: int) -> tuple[float, float]:
    """某个分数档对应的整次成本区间 `[low, high)`。

    `score_from_cost` 的逆运算：柱子、刻度、直方图分档都靠它，避免各写一份。
    """
    low = SCORE_FLOOR * 2 ** ((score - 0.5) / SCORE_STEP)
    high = SCORE_FLOOR * 2 ** ((score + 0.5) / SCORE_STEP)
    return low, high


def score_of_cost(cost: float) -> float:
    """代价（TU）→ **连续**分值（不取整）。图上的标记线用这个定位。"""
    if cost <= 0:
        raise UnitError(f"代价必须为正：{cost}")
    return math.log2(cost / SCORE_FLOOR) * SCORE_STEP
