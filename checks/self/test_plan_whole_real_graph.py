"""整次口径在真实 26.3 动作图上的两条自检：可达性与顺序一致性。

纯逻辑用例在 `tests/solving/test_plan_whole.py`。
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from bingo_grading.plan import ActionSet, solve
from bingo_grading.plan.whole import whole_choice
from bingo_grading.sources import actionsets

from .._support import requires

_REAL_GRAPH_ITEMS = (
    "minecraft:chainmail_boots",
    "minecraft:birch_hanging_sign",
    "minecraft:black_shulker_box",
    "minecraft:respawn_anchor",
    "minecraft:bamboo_shelf",
)

needs_real_graph = requires(
    actionsets.default_path("26.3").exists(),
    "需要先跑 `bg index actions` 生成落盘动作图",
)


def _real_graph():
    aset = actionsets.read(actionsets.default_path("26.3")).actionset
    curves = solve(aset, _REAL_GRAPH_ITEMS[0], 1.0, prune_dominated=True).curves
    return aset, curves


@needs_real_graph
def test_real_graph_items_are_reachable() -> None:
    """数据完整性：这几件在完整 26.3 动作图上应可达，且自付成本之和等于总价。

    与顺序一致性分开测：数据缺口（例如缺 shulker_shell）只让本条失败。
    """
    aset, curves = _real_graph()
    for item in _REAL_GRAPH_ITEMS:
        tree = whole_choice(aset, curves, item, 1.0, want_children=True)
        assert tree.feasible, item
        # 从各步自付成本核对总价，共用的前置只付一次。
        pending = [tree]
        total = 0.0
        while pending:
            step = pending.pop()
            total += step.own_cost
            pending.extend(step.children)
        assert tree.cost == pytest.approx(total), item


@needs_real_graph
def test_whole_order_on_real_graph() -> None:
    """逐件求解和共用缓存应得到同一棵树，反转候选和前置顺序也一样。

    不要求每件都可达：不可达的物品也必须在各种顺序下一致地不可达。
    """
    aset, curves = _real_graph()
    items = _REAL_GRAPH_ITEMS
    fresh = {item: whole_choice(aset, curves, item, 1.0, want_children=True) for item in items}
    assert any(tree.feasible for tree in fresh.values()), "动作图上没有一件可达，顺序测试失去意义"

    reversed_curves = {
        name: replace(curve, segments=curve.segments[::-1]) for name, curve in curves.items()
    }
    backwards = ActionSet(
        aset.label, tuple(replace(a, requires=a.requires[::-1]) for a in aset.actions[::-1])
    )
    for actions, lookup in ((aset, curves), (backwards, reversed_curves)):
        by_id = {a.action_id: a for a in actions.actions}
        memo = {}
        for item in reversed(items):
            tree = whole_choice(
                actions, lookup, item, 1, actions_by_id=by_id, memo=memo, want_children=True,
            )
            assert tree == fresh[item]
            bare = whole_choice(actions, lookup, item, 1, actions_by_id=by_id, memo=memo)
            assert bare.cost == tree.cost and bare.variance == tree.variance
            assert not bare.children
