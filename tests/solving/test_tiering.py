"""维度入口锚点：从当前动作图动态求 `TierScale`。"""

from __future__ import annotations

from bingo_grading import tiering


def _gate_actionset(nether: float = 10.0, the_end: float = 20.0):
    from bingo_grading.plan import Action, ActionSet, Requirement

    return ActionSet(
        label="gates",
        actions=(
            Action(
                action_id="portal:nether_gate",
                item=tiering.NETHER_ACCESS,
                cost=nether,
                yields={tiering.NETHER_ACCESS: 1.0},
            ),
            Action(
                action_id="portal:end_gate",
                item=tiering.THE_END_ACCESS,
                cost=the_end,
                yields={tiering.THE_END_ACCESS: 1.0},
                requires=(Requirement(tiering.NETHER_ACCESS, 1.0),),
            ),
        ),
    )


def test_scale_for_graph_reads_gate_costs_from_current_graph() -> None:
    scale = tiering.scale_for_graph(_gate_actionset(10.0, 20.0))
    assert scale is not None
    # 末地门依赖下界门：整次成本 = 20 + 10
    assert scale.nether_gate == 10.0
    assert scale.end_gate == 30.0
    changed = tiering.scale_for_graph(_gate_actionset(12.0, 20.0))
    assert changed is not None
    assert changed.nether_gate == 12.0
    assert changed.end_gate == 32.0


def test_scale_for_graph_returns_none_when_graph_has_no_gates() -> None:
    from bingo_grading.plan import Action, ActionSet

    aset = ActionSet(
        "plain",
        (Action("get", "minecraft:stone", 1.0, {"minecraft:stone": 1.0}),),
    )
    assert tiering.scale_for_graph(aset) is None
