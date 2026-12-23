"""难度表：整次调用口径在真实动作图上的四条自检。

纯逻辑的置信度与表格输出在 `tests/solving/test_grade.py`。
依赖统计快照与来源索引；缺失时告警并跳过。
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from bingo_grading import grade
from bingo_grading.case.context import CaseContext
from bingo_grading.plan import solve
from bingo_grading.plan.whole import whole_choice
from bingo_grading.sources import actions

from .._support import requires

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "data" / "stats" / "26.3"
INDEX = ROOT / "build" / "26.3" / "source_index.jsonl"

pytestmark = requires(
    SNAPSHOT.exists() and INDEX.exists(),
    f"缺少统计快照 {SNAPSHOT} 或来源索引 {INDEX}",
)


def test_whole_cost_beats_shortcut_route(ctx: CaseContext) -> None:
    """绿宝石的最优「均摊」是跑一趟试炼大厅，但拿第一颗不该按那一趟算。"""
    built = actions.build(ctx, "minecraft:emerald")
    solved = solve(built.actionset(), "minecraft:emerald", 1.0)
    cost, action_id, _, _ = grade.best_whole_cost(
        built.actionset(), solved.curves, "minecraft:emerald", 1.0
    )
    assert cost is not None
    # 均摊口径给出 ~0.6 TU，直接拿来当难度会低一个数量级。
    assert cost > solved.plan.cost
    # 整次成本与均摊应当同一量级：既不能「一趟 100 个箱子」摊成单件几分钱，
    # 也不该反过来变成跑几十趟。用倍数而不是绝对值，免得到处跟着标尺改。
    assert cost < solved.plan.cost * 30, (
        f"整次成本 {cost:.2f} vs 均摊 {solved.plan.cost:.2f}，差距过大"
    )
    assert action_id != "loot:trial_chambers", "没能绕开那一趟试炼大厅"


def test_whole_cost_recurses_into_inputs(ctx: CaseContext) -> None:
    """原料也按整次计价：只对目标层取整会让「买一整批原料」按均摊算。"""
    built = actions.build(ctx, "minecraft:ender_eye")
    solved = solve(built.actionset(), "minecraft:ender_eye", 1.0)
    cost, action_id, _, _ = grade.best_whole_cost(
        built.actionset(), solved.curves, "minecraft:ender_eye", 1.0
    )
    assert cost is not None
    assert action_id.startswith("craft:")
    # 末影之眼 = 末影珍珠 + 烈焰粉，两者都得整次买，所以必须高于均摊。
    #
    # 阈值不能定得太紧：整次与均摊的差距是「余数那一次」，其相对大小是
    # `1/calls`。低掉落率来源（`roam:` 打 188 只才掉 1 个）的 `calls` 很大，
    # 余数占比自然很小——实测末影之眼现在只差 5%。这里只要分清「有递归」
    # （差几个百分点）和「没递归」（两者完全相同），所以取 2%。
    assert cost > solved.plan.cost * 1.02, (
        f"整次 {cost:.2f} 与均摊 {solved.plan.cost:.2f} 几乎相同，原料层可能没递归"
    )


def test_whole_cost_converges_to_amortised_at_large_demand(ctx: CaseContext) -> None:
    """需求很大时整次口径向均摊收敛——两者的差距只有余数那一次。"""
    built = actions.build(ctx, "minecraft:coal")
    aset = built.actionset()
    solved = solve(aset, "minecraft:coal", 32.0)
    whole, _, _, _ = grade.best_whole_cost(aset, solved.curves, "minecraft:coal", 32.0)
    assert whole is not None
    # 32 件时不该再出现数量级的偏差（N=1 时是 10 倍）。
    # 注意只断言上界：整次可以**比均摊更便宜**，因为它会按整次重新组合来源，
    # 而均摊的 `_pick` 受容量与枚举限制未必找到同一组合
    # （实测 coal N=32：均摊走海底废墟 5.55，整次走「挖试炼废墟的煤炭块再拆开」5.26）。
    assert whole <= solved.plan.cost * 2.0, (
        f"整次 {whole:.2f} vs 均摊 {solved.plan.cost:.2f}，差距仍然过大"
    )


def test_atomic_routes_are_rounded_up(ctx: CaseContext) -> None:
    """跑一趟只产出一小部分需求时，必须付整趟：调用次数向上取整。"""
    built = actions.build(ctx, "minecraft:elytra")
    aset = built.actionset()
    solved = solve(aset, "minecraft:elytra", 1.0)
    cost, action_id, _, _ = grade.best_whole_cost(
        aset, solved.curves, "minecraft:elytra", 1.0
    )
    assert action_id.startswith("loot:")
    assert cost is not None
    # 末地船每处只有约 0.5 个鞘翅：一趟凑不够一整件，必须跑 2 趟。
    choice = whole_choice(aset, solved.curves, "minecraft:elytra", 1.0)
    per_trip = aset.get(choice.action_id).effective_yield("minecraft:elytra")
    assert choice.calls == math.ceil(1.0 / per_trip - 1e-9)
    assert choice.calls > 1.0, "产出不足一件时必须多于一趟"
    action = aset.get(choice.action_id)
    assert choice.own_cost == pytest.approx(
        action.cost * choice.calls + sum(amount for _, amount in action.overhead)
    )
    # **不能**断言「整次 ≥ 均摊」：整次会把同一条路线里重复的 `once` 前置
    # （`capability:the_end_access` 这类）只收一次，均摊口径的宽松递归会收两遍，
    # 所以整次可能更便宜。另外均摊按「买 1 颗末影珍珠」选来源再乘 12，会选没有
    # 固定路费的猪灵交易；整次按 12 颗选，走一趟诡异森林更省（实测 elytra
    # 1207 vs 1581）。取整本身由上面几条断言守着，这里只要求不出现数量级偏差。
    assert cost >= solved.plan.cost * 0.5, (
        f"整次 {cost:.2f} 比均摊 {solved.plan.cost:.2f} 低太多，取整可能失效"
    )
