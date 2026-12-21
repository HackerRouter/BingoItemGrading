"""数据驱动的路线锚点回归：读 `data/knowledge/anchors.json`，逐件对照当前路线。

锚点只记录「当前认可的最优整次路线 + 整次成本量级」，不重复各测试文件里的
语义断言（那些仍在原处）。新增锚点改 JSON，不改这里的代码。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bingo_grading import grade
from bingo_grading.anchors import load_anchors
from bingo_grading.case.context import CaseContext
from bingo_grading.plan import solve
from bingo_grading.sources import actions

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "data" / "stats" / "26.3"
INDEX = ROOT / "build" / "26.3" / "source_index.jsonl"

pytestmark = pytest.mark.skipif(
    not SNAPSHOT.exists() or not INDEX.exists(),
    reason=f"缺少快照 {SNAPSHOT} 或来源索引 {INDEX}",
)


@pytest.fixture(scope="module")
def anchored_routes(ctx: CaseContext):
    """一次联合建图覆盖全部锚点，再逐件取整次路线与成本。"""
    anchors = load_anchors()
    assert anchors, "锚点清单为空"
    items = [anchor.item for anchor in anchors]
    built = actions.build(ctx, items[0], extra_targets=items[1:])
    actionset = built.actionset()
    solved = solve(actionset, items[0], 1.0)
    by_id = {action.action_id: action for action in actionset.actions}
    memo: dict = {}
    routes = {}
    for anchor in anchors:
        cost, action_id, _label, _variance = grade.best_whole_cost(
            actionset,
            solved.curves,
            anchor.item,
            1.0,
            actions_by_id=by_id,
            memo=memo,
        )
        routes[anchor.item] = (cost, action_id or None)
    return anchors, routes


def test_route_anchors_hold(anchored_routes) -> None:
    anchors, routes = anchored_routes
    problems: list[str] = []
    for anchor in anchors:
        cost, action_id = routes[anchor.item]
        if anchor.expect_route is None:
            if cost is not None:
                problems.append(
                    f"{anchor.item}: 预期不可行，实际 route={action_id!r} cost={cost:.2f}"
                )
            continue
        if cost is None:
            problems.append(
                f"{anchor.item}: 预期 route={anchor.expect_route!r}，实际不可行"
            )
            continue
        if action_id != anchor.expect_route:
            problems.append(
                f"{anchor.item}: 路线变了：预期 {anchor.expect_route!r}，"
                f"实际 {action_id!r}"
            )
            continue
        expected = anchor.expect_whole_cost_tu
        if expected is None:
            continue
        if abs(cost - expected) > anchor.tolerance * expected:
            problems.append(
                f"{anchor.item}: 整次成本 {cost:.2f} 偏离基线 {expected:.2f}"
                f"（容差 {anchor.tolerance:.0%}）"
            )
    assert not problems, "路线锚点漂移（确认是有意改动后更新 anchors.json）：\n" + "\n".join(
        problems
    )
