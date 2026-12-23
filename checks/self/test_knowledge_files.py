"""知识表加载与校验。"""

from __future__ import annotations

from pathlib import Path

import pytest

from bingo_grading import paths
from bingo_grading.sources.knowledge import (
    KnowledgeError,
    load_routes,
    load_structure_maps,
    load_structure_maps_for,
    probabilities_table,
)

from .._support import PACK, requires

needs_knowledge = requires(
    (paths.KNOWLEDGE_ROOT / "routes.toml").exists(),
    f"缺少知识表 {paths.KNOWLEDGE_ROOT / 'routes.toml'}",
)


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path



@needs_knowledge
def test_repository_knowledge_files_load() -> None:
    root = paths.KNOWLEDGE_ROOT
    assert probabilities_table().table
    routes = load_routes(root / "routes.toml")
    assert routes.underground_blocks
    # 映射由 `bg data ingest` 派生到 `data/stats/<pack>/structure_sets.json`，
    # TOML 只剩不可派生的别名，所以这里走 `load_structure_maps_for`。
    if paths.stats_pack(PACK) is not None:
        structures = load_structure_maps_for(PACK)
        assert structures.set_for_table("minecraft:chests/village/village_temple") == "minecraft:villages"
        assert "minecraft:trial_chambers" in structures.underground_sets
