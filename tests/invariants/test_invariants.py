"""全库不变量：同一批数据上永远该成立的性质。

这些断言不问「某个数是多少」，只问「形状不可能变成什么样」。它们替代
「逐件展开合成图人工核对」的一部分：违反任一条就说明某个 handler 静默出错，
应当展开对应物品的路线（`bg plan --item X --graph-out`）定位。

依赖落盘的 `build/<pack>/actions.jsonl`；缺失时整模块跳过。
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from bingo_grading.plan import Curve, Segment, merge
from bingo_grading.plan.actions import MODE_ONCE
from bingo_grading.sources import actionsets

ROOT = Path(__file__).resolve().parents[2]
GRAPH = actionsets.default_path("26.3")

needs_graph = pytest.mark.skipif(
    not GRAPH.exists(), reason=f"需要先跑 `bg index actions` 生成 {GRAPH}"
)


# ---------------------------------------------------------------- 供给曲线（纯逻辑）


def test_marginal_cost_is_non_decreasing() -> None:
    """曲线按单价升序拼接：第 n+1 件的边际成本不低于第 n 件。

    注意平均成本**可以**上升（跨到更贵的一段后，边际 > 平均），
    所以这里断言的是边际而不是单位成本。
    """
    curve = merge(
        Curve.of([Segment("cheap", 2.0, 3.0)]),
        Curve.of([Segment("dear", 5.0, 10.0)]),
    )
    margins = [curve.cost(n + 1) - curve.cost(n) for n in range(0, 12)]
    assert margins == sorted(margins)


def test_average_cost_is_bounded_by_the_dearest_segment() -> None:
    """平均成本不会超过最贵一段的单价。"""
    curve = merge(
        Curve.of([Segment("cheap", 2.0, 3.0)]),
        Curve.of([Segment("dear", 5.0, 10.0)]),
    )
    for demand in range(1, 14):
        assert curve.cost(demand) / demand <= 5.0 + 1e-9


def test_total_cost_never_decreases_with_demand() -> None:
    curve = merge(
        Curve.of([Segment("cheap", 2.0, 3.0)]),
        Curve.of([Segment("dear", 5.0, 10.0)]),
    )
    costs = [curve.cost(demand) for demand in range(1, 14)]
    assert costs == sorted(costs)


# ---------------------------------------------------------------- 落盘动作图


@pytest.fixture(scope="module")
def graph():
    return actionsets.read(GRAPH)


@needs_graph
def test_action_ids_are_unique(graph) -> None:
    """`emit` 已按 `(action_id, item)` 去重；ID 撞车会让来源数量随深度漂移。"""
    ids = [action.action_id for action in graph.actionset.actions]
    assert len(ids) == len(set(ids))


@needs_graph
def test_no_action_lists_the_same_requirement_twice(graph) -> None:
    for action in graph.actionset.actions:
        items = [req.item for req in action.requires]
        assert len(items) == len(set(items)), action.action_id


@needs_graph
def test_costs_are_finite_and_non_negative(graph) -> None:
    """溢出、NaN 传播、负成本都会让整条路线静默变成「免费」。"""
    for action in graph.actionset.actions:
        assert math.isfinite(action.cost), action.action_id
        assert action.cost >= 0, action.action_id


@needs_graph
def test_every_action_yields_something(graph) -> None:
    for action in graph.actionset.actions:
        assert action.yields, action.action_id
        assert sum(action.yields.values()) > 0, action.action_id


@needs_graph
def test_once_quantity_is_one_unless_capability(graph) -> None:
    """`once` 不乘调用次数，所以数量恒为 1。

    例外是 `capability:` 前置：那里的 qty 表示「有几个村民 / 站点」，
    由池大小除以槽位算出，语义与普通物品前置不同。
    """
    bad = [
        (action.action_id, req.item, req.qty)
        for action in graph.actionset.actions
        for req in action.requires
        if req.mode == MODE_ONCE
        and not req.item.startswith("capability:")
        and req.qty != 1.0
    ]
    assert not bad, f"`once` 前置的数量必须是 1：{bad[:5]}"


@needs_graph
def test_header_reports_no_missing_prerequisites(graph) -> None:
    """前置物品在图上没有任何产出 → 该动作会被 `tiers` 静默丢弃。

    工具名拼错（`wood_pickaxe` vs `wooden_pickaxe`）就是这样藏了一整轮。
    """
    assert graph.header.get("missing_prereq_items") == 0, graph.header.get(
        "missing_prereqs"
    )


@needs_graph
def test_header_reports_no_items_without_actions(graph) -> None:
    """有来源记录但造不出任何动作 = 覆盖缺口，头部必须为 0。"""
    assert graph.header.get("no_action_items") == 0, graph.header.get(
        "no_action_examples"
    )


@needs_graph
def test_every_target_is_produced_by_some_action(graph) -> None:
    """目标物品必须出现在某个动作的 `yields` 里，否则求解器只能判不可达。"""
    produced = {
        name for action in graph.actionset.actions for name in action.yields
    }
    missing = sorted(set(graph.targets) - produced)
    assert not missing, f"目标物品没有任何产出动作：{missing[:10]}"
