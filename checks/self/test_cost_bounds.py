"""全库成本下界（TODO §5.1）：整次成本不得低于最便宜原料的整次成本。

判据在 `anchors.below_cheapest_ingredient`：只比较「拿 1 件产出至少要消耗
≥ 1 件某 `per_use` 原料」的边（按 `qty / yields` 折算后仍 ≥ 1）。此时

    whole(产出) >= whole(原料)

必然成立；违反说明模型把产出算得比原料还便宜。`bg audit` 已把同一判据做成
报告；这里把它固化成常驻检查，不依赖手工更新 `build/all_*.json`。

依赖落盘动作图（`bg index actions`）与全库评分（本检查现场跑一次）。
"""

from __future__ import annotations

import json
from pathlib import Path

from bingo_grading import anchors, cli

from .._support import GRAPH, PACK, data_available, graph_available, requires

pytestmark = requires(
    data_available() and graph_available(),
    "需要统计快照、来源索引与落盘动作图",
)


def _actions_by_id() -> dict[str, dict]:
    actions: dict[str, dict] = {}
    for line in GRAPH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if isinstance(row, dict) and row.get("action_id"):
            actions[row["action_id"]] = row
    return actions


def test_whole_cost_is_not_below_cheapest_ingredient(tmp_path: Path, capsys) -> None:
    """全库整次成本与最便宜原料的严格下界：0 违规。"""
    out_path = tmp_path / "all.json"
    rc = cli.main(
        ["grade", "--all", "--pack-version", PACK, "--out", str(out_path)]
    )
    capsys.readouterr()  # 进度条与摘要走终端，不污染输出
    assert rc == 0, (
        "bg grade --all 失败（动作图可能已过期，先跑 `bg index actions`）"
    )
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    report = anchors.below_cheapest_ingredient(payload["items"], _actions_by_id())
    assert report["checked_edges"] > 0, "没有可检查的边：判据失效"
    assert not report["violations"], (
        "整次成本低于最便宜原料（严格下界违规）：\n"
        + "\n".join(
            f"{entry['item']}: {entry['whole_cost_tu']} < "
            f"{entry['ingredient']} {entry['ingredient_whole_cost_tu']} "
            f"（ratio={entry['ratio']}）"
            for entry in report["violations"][:20]
        )
    )
