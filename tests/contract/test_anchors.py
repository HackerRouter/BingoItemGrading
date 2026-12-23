"""路线锚点清单与审计判据（纯逻辑 + JSON 契约）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bingo_grading import anchors
from bingo_grading.anchors import Anchor, AnchorError



def test_load_anchors_rejects_bad_entries(tmp_path: Path) -> None:
    def write(payload: dict) -> Path:
        target = tmp_path / "anchors.json"
        target.write_text(json.dumps(payload), encoding="utf-8")
        return target

    good = {
        "item": "minecraft:coal",
        "kind": "regression",
        "why": "测试",
        "expect": {"route": "mine:vein:coal_ore"},
    }
    with pytest.raises(AnchorError, match="schema"):
        anchors.load_anchors(write({"schema": 99, "anchors": []}))
    dup = write({"schema": 1, "anchors": [good, good]})
    with pytest.raises(AnchorError, match="重复"):
        anchors.load_anchors(dup)
    bad_kind = write(
        {"schema": 1, "anchors": [{**good, "kind": "other"}]}
    )
    with pytest.raises(AnchorError, match="kind"):
        anchors.load_anchors(bad_kind)
    no_why = write(
        {"schema": 1, "anchors": [{key: value for key, value in good.items() if key != "why"}]}
    )
    with pytest.raises(AnchorError, match="why"):
        anchors.load_anchors(no_why)
    no_expect = write(
        {"schema": 1, "anchors": [{key: value for key, value in good.items() if key != "expect"}]}
    )
    with pytest.raises(AnchorError, match="expect.route"):
        anchors.load_anchors(no_expect)
    infeasible_with_cost = write(
        {
            "schema": 1,
            "anchors": [
                {
                    **good,
                    "expect": {"route": None, "whole_cost_tu": 1.0},
                }
            ],
        }
    )
    with pytest.raises(AnchorError, match="不可行"):
        anchors.load_anchors(infeasible_with_cost)


def test_single_route_upstream_multi_requires_distinct_subjects() -> None:
    rows = [
        {"item": "minecraft:a", "confidence": "low", "route": "craft:a"},
        {"item": "minecraft:b", "confidence": "low", "route": "craft:b"},
        {"item": "minecraft:c", "confidence": "high", "route": "craft:c"},
    ]
    actions = [
        {"action_id": "craft:a", "yields": {"minecraft:a": 1.0}},
        {"action_id": "craft:b", "yields": {"minecraft:b": 1.0}},
        {"action_id": "craft:c", "yields": {"minecraft:c": 1.0}},
    ]
    source_rows = [
        {"item": "minecraft:a", "source_type": "loot_table", "subject": "chests/a"},
        {"item": "minecraft:a", "source_type": "loot_table", "subject": "chests/b"},
        {"item": "minecraft:b", "source_type": "loot_table", "subject": "chests/a"},
        {"item": "minecraft:b", "source_type": "loot_table", "subject": "chests/a"},
        {"item": "minecraft:c", "source_type": "loot_table", "subject": "chests/a"},
        {"item": "minecraft:c", "source_type": "mob_drop", "subject": "mob"},
    ]
    total, candidates = anchors.single_route_upstream_multi(rows, actions, source_rows)
    assert total == 2  # a / b：单路线且 confidence != high；c 是 high
    assert [entry["item"] for entry in candidates] == ["minecraft:a"]
    entry = candidates[0]
    assert entry["upstream_count"] == 2
    # 同一主体的多条记录合成一条，不冒充跨主体。
    assert anchors.source_groups(source_rows)["minecraft:b"] == [
        {"source_type": "loot_table", "subject": "chests/a", "records": 2}
    ]


def test_below_cheapest_ingredient_uses_scaled_lower_bound() -> None:
    rows = [
        {"item": "minecraft:out", "whole_cost_tu": 5.0, "route": "craft:out"},
        {"item": "minecraft:batch", "whole_cost_tu": 5.0, "route": "craft:batch"},
        {"item": "minecraft:once", "whole_cost_tu": 5.0, "route": "craft:once"},
        {"item": "minecraft:in", "whole_cost_tu": 10.0, "route": "craft:in"},
    ]
    actions = {
        "craft:out": {
            "action_id": "craft:out",
            "yields": {"minecraft:out": 1.0},
            "requires": [{"item": "minecraft:in", "mode": "per_use", "qty": 1.0}],
        },
        "craft:batch": {
            "action_id": "craft:batch",
            "yields": {"minecraft:batch": 4.0},
            "requires": [{"item": "minecraft:in", "mode": "per_use", "qty": 1.0}],
        },
        "craft:once": {
            "action_id": "craft:once",
            "yields": {"minecraft:once": 1.0},
            "requires": [{"item": "minecraft:in", "mode": "once", "qty": 1.0}],
        },
    }
    result = anchors.below_cheapest_ingredient(rows, actions)
    assert result["checked_edges"] == 1
    assert result["checked_actions"] == 1
    violation = result["violations"][0]
    assert violation["item"] == "minecraft:out"
    assert violation["ingredient"] == "minecraft:in"
    assert violation["ratio"] == pytest.approx(0.5)


def test_whole_amortised_spread_threshold_and_inversion() -> None:
    rows = [
        {"item": "minecraft:at", "whole_cost_tu": 30.0, "cost_tu": 10.0},
        {"item": "minecraft:near", "whole_cost_tu": 29.0, "cost_tu": 10.0},
        {"item": "minecraft:inverted", "whole_cost_tu": 9.0, "cost_tu": 10.0},
        {"item": "minecraft:missing", "whole_cost_tu": None, "cost_tu": 1.0},
    ]
    result = anchors.whole_amortised_spread(rows, threshold=3.0)
    assert result["measured"] == 3
    assert result["whole_below_cost"] == 1
    assert [entry["item"] for entry in result["items"]] == ["minecraft:at"]
    assert result["items"][0]["ratio"] == pytest.approx(3.0)


def test_anchor_drift_reports_route_and_cost_changes() -> None:
    loaded = [
        Anchor("minecraft:a", "regression", "x", "craft:a", 10.0, 0.1),
        Anchor("minecraft:b", "regression", "y", None),
        Anchor("minecraft:missing", "fixture", "z", "craft:missing"),
    ]
    rows = [
        {"item": "minecraft:a", "route": "craft:a", "whole_cost_tu": 10.5},
        {"item": "minecraft:b", "route": "craft:b", "whole_cost_tu": 1.0},
    ]
    drift = {entry["item"]: entry for entry in anchors.anchor_drift(loaded, rows)}
    assert set(drift) == {"minecraft:b", "minecraft:missing"}
    assert drift["minecraft:b"]["reason"] == "route"
    assert drift["minecraft:missing"]["reason"] == "missing_from_grade"

    rows[0]["whole_cost_tu"] = 20.0
    drift = {
        entry["item"]: entry
        for entry in anchors.anchor_drift(loaded[:1], rows)
    }
    assert drift["minecraft:a"]["reason"] == "whole_cost_tu"


def test_anchor_list_knows_its_pack(tmp_path: Path) -> None:
    """锚点只对登记它的版本有效；没写版本的旧清单照旧使用。"""
    path = tmp_path / "anchors.json"
    path.write_text('{"schema": 1, "scenario": {"pack_version": "26.3"}, "anchors": []}', encoding="utf-8")
    assert anchors.scenario_pack(path) == "26.3"
    path.write_text('{"schema": 1, "anchors": []}', encoding="utf-8")
    assert anchors.scenario_pack(path) is None
