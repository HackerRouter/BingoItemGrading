"""附魔定义、概率与精准采集能力映射。"""

from __future__ import annotations

from pathlib import Path

import pytest

from bingo_grading.enchantments import (
    EnchantmentCatalog,
    EnchantmentDef,
    enchanted_book_capability,
    silk_loot_capability_yields,
    silk_need_capability,
    silk_tool_capability,
)
from bingo_grading.tags import TagSet



def _def(
    eid: str,
    *,
    weight: int = 1,
    max_level: int = 1,
    supported: frozenset[str],
    exclusive: frozenset[str] = frozenset(),
    min_base: int = 0,
    max_base: int = 100,
) -> EnchantmentDef:
    return EnchantmentDef(
        id=eid,
        weight=weight,
        max_level=max_level,
        min_cost_base=min_base,
        min_cost_per_level=0,
        max_cost_base=max_base,
        max_cost_per_level=0,
        anvil_cost=1,
        supported_items=supported,
        primary_items=None,
        exclusive_set=exclusive,
    )


def _synthetic_catalog() -> EnchantmentCatalog:
    tools = frozenset({"minecraft:pick"})
    mining_exclusive = frozenset({"minecraft:silk", "minecraft:fortune"})
    defs = {
        "minecraft:silk": _def(
            "minecraft:silk",
            supported=tools,
            exclusive=mining_exclusive,
        ),
        "minecraft:fortune": _def(
            "minecraft:fortune",
            supported=tools,
            exclusive=mining_exclusive,
        ),
        "minecraft:other": _def(
            "minecraft:other",
            supported=frozenset({"minecraft:pick", "minecraft:axe"}),
        ),
    }
    tags = TagSet(
        by_registry={
            "minecraft:enchantment": {
                "minecraft:pool": (
                    "minecraft:silk",
                    "minecraft:fortune",
                    "minecraft:other",
                ),
            },
            "minecraft:item": {
                "minecraft:picks": ("minecraft:pick",),
            },
        }
    )
    return EnchantmentCatalog(defs=defs, enchantable={}, tags=tags)



def test_random_enchantment_filters_incompatible_for_items() -> None:
    catalog = _synthetic_catalog()
    # 对镐：三个附魔都兼容 → 各 1/3；剑不兼容 → 0。
    pick = catalog.random_enchantment_probabilities(
        options="#minecraft:pool", item_id="minecraft:pick"
    )
    assert pick["minecraft:silk"] == pytest.approx(1 / 3)
    assert pick["minecraft:fortune"] == pytest.approx(1 / 3)
    assert pick["minecraft:other"] == pytest.approx(1 / 3)

    # 书不筛兼容：即使 supported 不含书，也按池均分。
    book = catalog.random_enchantment_probabilities(
        options="#minecraft:pool", item_id="minecraft:book", is_book=True
    )
    assert book["minecraft:other"] == pytest.approx(1 / 3)

    # only_compatible=False 时也不筛。
    loose = catalog.random_enchantment_probabilities(
        options=["minecraft:other"],
        item_id="minecraft:book",
        only_compatible=False,
    )
    assert loose == {"minecraft:other": pytest.approx(1.0)}


def test_silk_loot_capability_yields_aggregates_any_need() -> None:
    enchanted = {
        "minecraft:golden_pickaxe": {"minecraft:silk_touch": 0.2},
        "minecraft:golden_axe": {"minecraft:silk_touch": 0.1},
        "minecraft:golden_sword": {"minecraft:silk_touch": 0.5},
        "minecraft:enchanted_book": {"minecraft:silk_touch": 0.02},
    }
    yields = silk_loot_capability_yields(enchanted, scale=2.0)
    # 具体工具能力按自身数量放大。
    assert yields[silk_tool_capability("minecraft:golden_pickaxe")] == pytest.approx(0.4)
    assert yields[silk_tool_capability("minecraft:golden_axe")] == pytest.approx(0.2)
    # 剑不在精准采集工具里（silk_touch 不支持剑），不产生能力。
    assert silk_tool_capability("minecraft:golden_sword") not in yields
    # any 需求聚合两把可用工具；镐需求只含金镐。
    assert yields[silk_need_capability("any", "wood")] == pytest.approx(0.6)
    assert yields[silk_need_capability("pickaxe", "wood")] == pytest.approx(0.4)
    assert silk_need_capability("pickaxe", "stone") not in yields
    # 附魔书给书能力（通用附魔书能力键）。
    assert yields["capability:enchanted_book:minecraft:silk_touch"] == pytest.approx(0.04)


def test_silk_need_requires_matching_class_and_tier() -> None:
    yields = silk_loot_capability_yields(
        {"minecraft:iron_pickaxe": {"minecraft:silk_touch": 1.0}}
    )
    assert yields[silk_need_capability("pickaxe", "stone")] == pytest.approx(1.0)
    assert yields[silk_need_capability("pickaxe", "wood")] == pytest.approx(1.0)
    assert yields[silk_need_capability("any", "iron")] == pytest.approx(1.0)
    # 铁镐不满足钻石级需求，也不是斧/锹。
    assert silk_need_capability("pickaxe", "diamond") not in yields
    assert silk_need_capability("axe", "wood") not in yields


def test_select_distribution_is_deterministic() -> None:
    catalog = _synthetic_catalog()
    # 直接注入附魔能力值，避免依赖上游数据包。
    catalog.enchantable = {"minecraft:pick": 14}
    first = catalog.select_distribution(
        item_id="minecraft:pick",
        cost=30,
        options="#minecraft:pool",
        trials=200,
        key="deterministic",
    )
    second = catalog.select_distribution(
        item_id="minecraft:pick",
        cost=30,
        options="#minecraft:pool",
        trials=200,
        key="deterministic",
    )
    assert first == second
    success, probs = first
    assert 0.0 < success <= 1.0
    assert probs["minecraft:silk"] > 0.0
