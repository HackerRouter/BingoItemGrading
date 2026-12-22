"""Whole-library graph targets include items that can only be crafted."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bingo_grading.case.context import CaseContext
from bingo_grading.cli.grade_table import _whole_items
from bingo_grading.sources import index as source_index

from .._support import STATS, requires

SNAPSHOT = STATS


def _index(tmp_path: Path, items: list[str]) -> Path:
    path = tmp_path / "source_index.jsonl"
    header = {"index_schema": source_index.INDEX_SCHEMA, "label": "test"}
    rows = [header]
    for item in items:
        rows.append(
            {
                "index_schema": source_index.INDEX_SCHEMA,
                "item": item,
                "source_type": "block_drop",
                "subject": item,
                "route": "surface",
                "hard_prereq": [],
                "biomes": [],
                "notes": [],
                "cycles": [],
                "probabilistic": False,
                "probability": None,
                "is_reverse": False,
                "primary_source_hint": None,
                "rule_ref": "test",
                "family": "loot",
            }
        )
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    return path



@requires(SNAPSHOT.exists(), f"缺少统计快照 {SNAPSHOT}")
def test_recipe_outputs_cover_craft_only_items() -> None:
    outputs = set(CaseContext.load(SNAPSHOT).recipe_outputs(pack="26.3"))
    assert {"minecraft:ender_eye", "minecraft:blaze_powder", "minecraft:oak_boat"} <= outputs
