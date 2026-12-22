"""落盘动作图：序列化往返、指纹失效、目标子图。"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from bingo_grading.plan import Action, ActionSet, Requirement
from bingo_grading.plan import solve as solve_plan
from bingo_grading.plan.actions import MODE_ONCE, MODE_PER_USE
from bingo_grading.sources import actionsets
from bingo_grading.sources.actions.graph import GraphActions
from bingo_grading.case.sources.bundle import ActionBundle

from .._support import GRAPH, requires


def _actionset() -> ActionSet:
    return ActionSet(
        label="probe",
        actions=(
            Action(
                action_id="craft:b",
                item="minecraft:b",
                cost=1.0,
                yields={"minecraft:b": 1.0},
            ),
            Action(
                action_id="craft:a",
                item="minecraft:a",
                cost=1 / 3,
                yields={"minecraft:a": 2.0, "minecraft:c": 0.5},
                capacity=3.0,
                requires=(
                    Requirement("minecraft:b", 2.0),
                    Requirement("minecraft:fuel", 1.0, MODE_PER_USE),
                ),
                label="两个 b 换一个 a",
                source="calibration",
                race="trips",
                equivalents={"minecraft:c": 0.25},
                overhead=(("reach:overworld:y16", 2.5), ("reach:overworld:y16", 0.5)),
            ),
            Action(
                action_id="mine:fuel",
                item="minecraft:fuel",
                cost=0.0,
                yields={"minecraft:fuel": 4.0},
            ),
            Action(
                action_id="loot:unrelated",
                item="minecraft:z",
                cost=9.0,
                yields={"minecraft:z": 1.0},
            ),
        ),
    )



@pytest.mark.slow
@requires(GRAPH.exists(), f"需要先跑 `bg index actions` 生成落盘动作图 {GRAPH}")
def test_persisted_graph_solves_like_whole_graph() -> None:
    """真实落盘图上，子图求解与全图求解给出同一整次成本。"""
    from bingo_grading import grade as grade_module

    graph = actionsets.read(actionsets.default_path("26.3"))
    assert any(
        math.isinf(action.capacity) for action in graph.actionset.actions
    ), "`capacity: null` 必须读回无限次"
    solved = solve_plan(
        graph.actionset,
        graph.targets[0],
        1.0,
        prune_dominated=False,
    )
    by_id = {action.action_id: action for action in graph.actionset.actions}
    for name in ("minecraft:diamond", "minecraft:coal", "minecraft:glowstone_dust"):
        full, _, _, _ = grade_module.best_whole_cost(
            graph.actionset, solved.curves, name, 1.0, actions_by_id=by_id
        )
        subset = graph.subgraph(name)
        small = solve_plan(subset, name, 1.0, prune_dominated=False)
        whole, _, _, _ = grade_module.best_whole_cost(
            subset, small.curves, name, 1.0
        )
        assert whole == full, name
