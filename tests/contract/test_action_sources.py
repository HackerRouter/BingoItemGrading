"""`action.source` 的来源族登记表（TODO §5.1 判据一）。

`source` 的族名（第一个冒号前、`+` 拆段后）必须登记在
`sources/constants.py::ACTION_SOURCE_FAMILIES`；`Action.__post_init__` 构造时
就校验，拼错/未登记当场抛 `ActionError`（与 `ACTION_PREFIXES` 同一机制）。
落盘动作图上的族核对与 provenance join 在 `tests/invariants/test_provenance.py`。
"""

from __future__ import annotations

import pytest

from bingo_grading.plan.actions import Action, ActionError
from bingo_grading.sources.constants import ACTION_SOURCE_FAMILIES, source_families


def test_registry_is_bare_and_non_empty() -> None:
    """登记表存的是族名本身，不带冒号或 `+`。"""
    assert ACTION_SOURCE_FAMILIES
    bad = sorted(name for name in ACTION_SOURCE_FAMILIES if ":" in name or "+" in name)
    assert not bad, f"来源族必须是裸名：{bad}"


def test_source_families_handles_compound_sources() -> None:
    assert source_families("loot_expectation:minecraft:chests/x") == ("loot_expectation",)
    assert source_families("mob_density+loot_expectation") == (
        "mob_density",
        "loot_expectation",
    )
    assert source_families("mob_spawn:minecraft:zombie+code/mob_buckets") == (
        "mob_spawn",
        "code/mob_buckets",
    )
    assert source_families("biome_patch+block_density+wiki") == (
        "biome_patch",
        "block_density",
        "wiki",
    )
    # 没有冒号的族名整串（`bridge/entity_behaviour` 这类路径形态）。
    assert source_families("bridge/entity_behaviour") == ("bridge/entity_behaviour",)


def test_action_rejects_unregistered_source_family() -> None:
    """拼错一个字母都会当场拦下（动态拼接出来的也一样）。"""
    with pytest.raises(ActionError, match="未登记的来源族"):
        Action(
            action_id="craft:x",
            item="minecraft:x",
            cost=1.0,
            yields={"minecraft:x": 1.0},
            source="recpie:minecraft:x",
        )


def test_action_accepts_registered_and_empty_source() -> None:
    """空 source 与已登记族都能正常构造（构造本身就是断言：不抛异常）。"""
    empty = Action(
        action_id="craft:x", item="minecraft:x", cost=1.0, yields={"minecraft:x": 1.0}
    )
    known = Action(
        action_id="craft:x",
        item="minecraft:x",
        cost=1.0,
        yields={"minecraft:x": 1.0},
        source="recipe:minecraft:x",
    )
    assert empty.source == ""
    assert known.source == "recipe:minecraft:x"
