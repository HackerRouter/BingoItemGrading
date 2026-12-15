"""附魔定义、概率与精准采集能力映射。"""

from __future__ import annotations

from pathlib import Path

import pytest

from bingo_grading.enchantments import (
    EnchantmentCatalog,
    EnchantmentDef,
    enchanted_book_capability,
    load,
    silk_loot_capability_yields,
    silk_need_capability,
    silk_tool_capability,
)
from bingo_grading.sources.constructs import silk_need_for_block
from bingo_grading.tags import TagSet

ROOT = Path(__file__).resolve().parents[2]
DATAPACK = ROOT / "data" / "upstream" / "26.3" / "datapack"
MINING_FACTS = ROOT / "data" / "upstream" / "26.3" / "recipe-analysis" / "facts" / "mining.jsonl"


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


@pytest.mark.skipif(not DATAPACK.exists(), reason=f"缺少数据包目录 {DATAPACK}")
def test_real_pack_silk_touch_probabilities() -> None:
    catalog = load("26.3")
    loot = "#minecraft:on_random_loot"
    pick = catalog.random_enchantment_probabilities(
        options=loot, item_id="minecraft:golden_pickaxe"
    )
    axe = catalog.random_enchantment_probabilities(
        options=loot, item_id="minecraft:golden_axe"
    )
    sword = catalog.random_enchantment_probabilities(
        options=loot, item_id="minecraft:golden_sword"
    )
    book = catalog.random_enchantment_probabilities(
        options=loot, item_id="minecraft:book", is_book=True
    )
    # 26.3 数据：金镐兼容 6 个附魔、金斧 9 个；剑不支持精准采集；书不筛兼容（40 选 1）。
    assert pick["minecraft:silk_touch"] == pytest.approx(1 / 6)
    assert axe["minecraft:silk_touch"] == pytest.approx(1 / 9)
    assert "minecraft:silk_touch" not in sword
    assert book["minecraft:silk_touch"] == pytest.approx(1 / 40)
    # 附魔台 15 书架第三槽（30 级）的概率在合理范围，且确定性。
    first = catalog.table_enchant_probability(
        "minecraft:iron_pickaxe", "minecraft:silk_touch", trials=800
    )
    second = catalog.table_enchant_probability(
        "minecraft:iron_pickaxe", "minecraft:silk_touch", trials=800
    )
    assert first == second
    assert 0.05 < first < 0.35
    attempts = catalog.table_attempts(
        "minecraft:iron_pickaxe", "minecraft:silk_touch", trials=800
    )
    assert attempts == pytest.approx(1 / first)


@pytest.mark.skipif(not DATAPACK.exists(), reason=f"缺少数据包目录 {DATAPACK}")
def test_real_pack_trade_price_model() -> None:
    catalog = load("26.3")
    price_model = {
        "kind": "enchant_randomly",
        "clamp": 64,
        "doubled_by": "minecraft:double_trade_price",
    }
    # 随机附魔书平均价 21.2（不是区间 5–64 的中点 35）。
    assert catalog.expected_random_book_price(
        price_model, options="#minecraft:tradeable"
    ) == pytest.approx(21.2, abs=0.01)
    # 精准采集只有 1 级，单价 12；宝藏附魔 frost_walker 翻倍到 32。
    assert catalog.expected_enchant_price(
        price_model, "minecraft:silk_touch"
    ) == pytest.approx(12.0)
    assert catalog.expected_enchant_price(
        price_model, "minecraft:frost_walker"
    ) == pytest.approx(32.0)
    # 指定等级的价格：锋利 V = 2 + (5+50-1)/2 + 15 = 44。
    assert catalog.expected_enchant_price(
        price_model, "minecraft:sharpness", level=5
    ) == pytest.approx(44.0)
    assert enchanted_book_capability("minecraft:silk_touch") == (
        "capability:enchanted_book:minecraft:silk_touch"
    )
    assert (
        enchanted_book_capability("minecraft:sharpness", 5)
        == "capability:enchanted_book:minecraft:sharpness@5"
    )


@pytest.mark.skipif(not DATAPACK.exists(), reason=f"缺少数据包目录 {DATAPACK}")
def test_conditional_enchant_probability_supports_levels() -> None:
    from bingo_grading.sources.actions.trade import _conditional_enchant_probability

    catalog = load("26.3")
    offer = {
        "gives": {"id": "minecraft:enchanted_book"},
        "conditional": {
            "given_item_modifier": [
                {
                    "type": "minecraft:enchant_randomly",
                    "options": "#minecraft:tradeable",
                }
            ]
        },
    }
    # 任意等级：1/40；精确 1 级精准采集（maxLevel=1）仍为 1/40。
    assert _conditional_enchant_probability(
        offer, catalog, "minecraft:silk_touch"
    ) == pytest.approx(1 / 40)
    assert _conditional_enchant_probability(
        offer, catalog, "minecraft:silk_touch", level=1
    ) == pytest.approx(1 / 40)
    # 锋利 maxLevel=5：精确 5 级要再乘 1/5。
    assert _conditional_enchant_probability(
        offer, catalog, "minecraft:sharpness", level=5
    ) == pytest.approx(1 / 200)


@pytest.mark.skipif(not MINING_FACTS.exists(), reason=f"缺少挖掘事实 {MINING_FACTS}")
def test_silk_need_for_block_matches_tool_requirement() -> None:
    # 不要求正确工具的方块：任意精准采集工具都可以（金工具可用）。
    assert silk_need_for_block("minecraft:clay", pack="26.3") == silk_need_capability(
        "any", "wood"
    )
    # 石头类要求镐木级；金镐（木级）可用，但斧/锹不行。
    assert silk_need_for_block("minecraft:stone", pack="26.3") == silk_need_capability(
        "pickaxe", "wood"
    )
    # 铁矿要求石级镐（金工具不行，铁镐满足）。
    assert silk_need_for_block(
        "minecraft:iron_ore", pack="26.3"
    ) == silk_need_capability("pickaxe", "stone")
    # 雪要求锹。
    assert silk_need_for_block("minecraft:snow", pack="26.3") == silk_need_capability(
        "shovel", "wood"
    )
