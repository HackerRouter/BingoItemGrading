"""维度入口锚点：把当前动作图里的两道门折算成 `units.TierScale`。

入口成本每次都从当前动作图求解，取**整次调用口径**（需求 1 件），
与物品难度表使用的 `whole_cost_tu` 同源。解不出任一道门时返回 `None`，
调用方把 `tier` / `band` 留空，而不是退回一套过期的固定边界。
"""

from __future__ import annotations

import math

from . import units
from .plan.actions import ActionSet
from .plan.whole import whole_choice

NETHER_ACCESS = "capability:nether_access"
THE_END_ACCESS = "capability:the_end_access"
GATES = (NETHER_ACCESS, THE_END_ACCESS)


def _has_producer(actionset: ActionSet, item: str) -> bool:
    return any(item in action.yields for action in actionset.actions)


def gate_costs_from_curves(
    actionset: ActionSet, curves: dict
) -> tuple[float, float] | None:
    """两道门的整次成本；缺任一道或不可行时返回 `None`。"""
    by_id = {action.action_id: action for action in actionset.actions}
    memo: dict = {}
    costs: list[float] = []
    for gate in GATES:
        choice = whole_choice(
            actionset, curves, gate, 1.0, memo=memo, actions_by_id=by_id
        )
        cost = choice.cost
        if cost is None or not math.isfinite(cost) or cost <= 0:
            return None
        costs.append(float(cost))
    return costs[0], costs[1]


def scale_from_curves(actionset: ActionSet, curves: dict) -> units.TierScale | None:
    costs = gate_costs_from_curves(actionset, curves)
    if costs is None:
        return None
    try:
        return units.TierScale.from_gates(*costs)
    except units.UnitError:
        return None


def scale_for_graph(
    actionset: ActionSet, solved=None
) -> units.TierScale | None:
    """从当前动作图求锚点。

    优先复用 `solved.curves`；其中缺门时，在图上单独求两次门（当前图只有
    下界依赖时只补一次）。图上根本没有门（例如单件构建的小图或测试夹具）
    时返回 `None`。
    """
    if not all(_has_producer(actionset, gate) for gate in GATES):
        return None
    if solved is not None:
        scale = scale_from_curves(actionset, solved.curves)
        if scale is not None:
            return scale
    from .plan import solve as solve_plan

    curves: dict = {}
    # 末地门通常依赖下界门，一次求解就同时拿到两条曲线；缺哪条再补哪条。
    for gate in reversed(GATES):
        try:
            gate_solved = solve_plan(
                actionset, gate, 1.0, prune_dominated=True
            )
        except (ValueError, RuntimeError):
            return None
        curves.update(gate_solved.curves)
        scale = scale_from_curves(actionset, curves)
        if scale is not None:
            return scale
    return scale_from_curves(actionset, curves)
