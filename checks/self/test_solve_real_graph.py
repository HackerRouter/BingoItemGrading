"""求解器：拓扑序 DP、环的处理、路径无关性。"""

from __future__ import annotations

import pytest

from bingo_grading.plan import Action, ActionSet, Requirement
from bingo_grading.plan.actions import MODE_PER_USE
from bingo_grading.plan.solve import _component_order, solve
from bingo_grading.sources import actionsets

from .._support import GRAPH, requires


def _chain() -> ActionSet:
    """c → b → a，无环。"""
    return ActionSet(
        label="chain",
        actions=(
            Action(
                action_id="loot:a",
                item="minecraft:a",
                cost=10.0,
                yields={"minecraft:a": 1.0},
            ),
            Action(
                action_id="craft:b",
                item="minecraft:b",
                cost=1.0,
                yields={"minecraft:b": 2.0},
                requires=(Requirement("minecraft:a", 1.0),),
            ),
            Action(
                action_id="craft:c",
                item="minecraft:c",
                cost=1.0,
                yields={"minecraft:c": 1.0},
                requires=(Requirement("minecraft:b", 1.0),),
            ),
        ),
    )


def _ring() -> ActionSet:
    """a ↔ b 的环，a 另有外部入口。

    `craft:b_from_a` 一次吃 9 个 a 出 1 个 b，`craft:a_from_b` 一次吃 1 个 b
    出 9 个 a。两条合起来是「块/物」关系，不允许凭空变便宜。
    """
    return ActionSet(
        label="ring",
        actions=(
            Action(
                action_id="loot:a",
                item="minecraft:a",
                cost=10.0,
                yields={"minecraft:a": 1.0},
            ),
            Action(
                action_id="craft:b_from_a",
                item="minecraft:b",
                cost=0.0,
                yields={"minecraft:b": 1.0},
                requires=(Requirement("minecraft:a", 9.0, MODE_PER_USE),),
            ),
            Action(
                action_id="craft:a_from_b",
                item="minecraft:a",
                cost=0.0,
                yields={"minecraft:a": 9.0},
                requires=(Requirement("minecraft:b", 1.0, MODE_PER_USE),),
            ),
        ),
    )



@pytest.mark.slow
@requires(GRAPH.exists(), f"需要先跑 `bg index actions` 生成落盘动作图 {GRAPH}")
def test_dag_is_independent_of_graph_size() -> None:
    """真实图上：全图与单件子图给出同一个价格（分层会不一致）。

    这条是拓扑 DP 相对分层值迭代的实质差别：分层结果依赖「图里还有多少别的
    物品」（层数上限是全局的），而拓扑 DP 只依赖目标自己的依赖链。
    """
    graph = actionsets.read(actionsets.default_path("26.3"))
    whole = solve(graph.actionset, "minecraft:diamond", 1.0, prune_dominated=False)
    for name in ("minecraft:emerald", "minecraft:trident", "minecraft:diamond"):
        subset = graph.subgraph(name)
        small = solve(subset, name, 1.0, prune_dominated=False)
        assert small.curve_of(name).cost(1.0) == whole.curve_of(name).cost(1.0), name
