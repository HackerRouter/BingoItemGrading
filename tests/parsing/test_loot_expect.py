"""战利品表期望引擎。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bingo_grading.enchantments import EnchantmentCatalog, EnchantmentDef
from bingo_grading.loot.expect import expect, probability_at_least_once
from bingo_grading.loot.tables import LootTableError, load
from bingo_grading.tags import TagSet


def write_pack(root: Path, tables: dict[str, dict], namespace: str = "minecraft") -> Path:
    base = root / "data" / namespace / "loot_table"
    for table_id, doc in tables.items():
        path = base / f"{table_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")
    (root / "pack.mcmeta").write_text('{"pack": {}}', encoding="utf-8")
    return root


def item(name: str, **extra) -> dict:
    return {"type": "minecraft:item", "name": name, **extra}


def test_single_pool_single_item(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {"rolls": 3, "entries": [item("minecraft:coal")]},
                ]
            }
        },
    )
    tables = load([pack])
    result = expect("minecraft:chests/t", tables)
    assert result.per_item["minecraft:coal"] == pytest.approx(3.0)
    assert result.total_items == pytest.approx(3.0)


def test_weight_distribution(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {
                        "rolls": 100,
                        "entries": [
                            item("minecraft:a", weight=3),
                            item("minecraft:b", weight=1),
                        ],
                    }
                ]
            }
        },
    )
    tables = load([pack])
    result = expect("minecraft:chests/t", tables)
    assert result.per_item["minecraft:a"] == pytest.approx(75.0)
    assert result.per_item["minecraft:b"] == pytest.approx(25.0)


def test_missing_weight_defaults_to_one(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {
                        "rolls": 2,
                        "entries": [
                            item("minecraft:a"),
                            {"type": "minecraft:item", "name": "minecraft:b", "weight": 3},
                        ],
                    }
                ]
            }
        },
    )
    tables = load([pack])
    result = expect("minecraft:chests/t", tables)
    # 权重 1 : 3
    assert result.per_item["minecraft:a"] == pytest.approx(0.5)
    assert result.per_item["minecraft:b"] == pytest.approx(1.5)


def test_uniform_rolls_and_set_count(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {
                        "rolls": {"type": "minecraft:uniform", "min": 1, "max": 3},
                        "entries": [
                            item(
                                "minecraft:bone",
                                modifier={
                                    "type": "minecraft:set_count",
                                    "count": {"type": "minecraft:uniform", "min": 1, "max": 8},
                                },
                            )
                        ],
                    }
                ]
            }
        },
    )
    tables = load([pack])
    result = expect("minecraft:chests/t", tables)
    # E[rolls]=2, E[count]=4.5
    assert result.per_item["minecraft:bone"] == pytest.approx(9.0)


def test_binomial_count(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            item(
                                "minecraft:x",
                                modifier={
                                    "type": "minecraft:set_count",
                                    "count": {"type": "minecraft:binomial", "n": 10, "p": 0.25},
                                },
                            )
                        ],
                    }
                ]
            }
        },
    )
    tables = load([pack])
    result = expect("minecraft:chests/t", tables)
    assert result.per_item["minecraft:x"] == pytest.approx(2.5)


def test_table_bonus_uses_no_enchant_level(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "blocks/leaves": {
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            item(
                                "minecraft:stick",
                                condition={
                                    "type": "minecraft:table_bonus",
                                    "chances": [0.02, 0.022, 0.025],
                                },
                            )
                        ],
                    }
                ]
            }
        },
    )
    tables = load([pack])
    result = expect("minecraft:blocks/leaves", tables)
    assert result.per_item["minecraft:stick"] == pytest.approx(0.02)
    assert any("无附魔级" in text for text in result.assumptions)


def test_entry_condition_multiplied(tmp_path: Path) -> None:
    """条目自身条件必须乘进去；漏了会让概率变成 1。"""
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            item("minecraft:rare", condition={"type": "minecraft:random_chance", "chance": 0.1})
                        ],
                    }
                ]
            }
        },
    )
    tables = load([pack])
    result = expect("minecraft:chests/t", tables)
    assert result.per_item["minecraft:rare"] == pytest.approx(0.1)


def test_pool_condition_multiplied(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {
                        "rolls": 1,
                        "condition": {"type": "minecraft:random_chance", "chance": 0.5},
                        "entries": [item("minecraft:x")],
                    }
                ]
            }
        },
    )
    tables = load([pack])
    assert expect("minecraft:chests/t", tables).per_item["minecraft:x"] == pytest.approx(0.5)


def test_alternatives_first_match(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "blocks/leaves": {
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            {
                                "type": "minecraft:alternatives",
                                "children": [
                                    item(
                                        "minecraft:leaves",
                                        condition={"type": "minecraft:tool/can_shear"},
                                    ),
                                    item(
                                        "minecraft:sapling",
                                        condition={"type": "minecraft:random_chance", "chance": 0.05},
                                    ),
                                ],
                            }
                        ],
                    }
                ]
            }
        },
    )
    tables = load([pack])

    with_tool = expect("minecraft:blocks/leaves", tables, tool_probability=1.0)
    assert with_tool.per_item["minecraft:leaves"] == pytest.approx(1.0)
    assert "minecraft:sapling" not in with_tool.per_item

    bare = expect("minecraft:blocks/leaves", tables, tool_probability=0.0)
    assert bare.per_item["minecraft:sapling"] == pytest.approx(0.05)
    assert "minecraft:leaves" not in bare.per_item


def test_match_block_age_compares_against_mature_max(tmp_path: Path) -> None:
    """`age` 条件真的比较最大值：pitcher_crop 的未成熟分支不该吃掉成熟分支。

    以前 `age` 被当作恒成立，`alternatives` 第一条 `age=0` 就把份额吃光，
    `blocks/pitcher_crop` 算成 `pitcher_pod` 而不是成熟植株的 `pitcher_plant`。
    """

    def branch(name: str, age: int) -> dict:
        return item(
            name,
            condition={
                "type": "minecraft:all_of",
                "terms": [
                    {
                        "type": "minecraft:match_block",
                        "blocks": "minecraft:pitcher_crop",
                        "state": {"age": str(age)},
                    },
                    {
                        "type": "minecraft:match_block",
                        "blocks": "minecraft:pitcher_crop",
                        "state": {"half": "lower"},
                    },
                ],
            },
        )

    pack = write_pack(
        tmp_path / "pack",
        {
            "blocks/pitcher_crop": {
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            {
                                "type": "minecraft:alternatives",
                                "children": [
                                    branch("minecraft:pitcher_pod", 0),
                                    branch("minecraft:pitcher_pod", 3),
                                    branch("minecraft:pitcher_plant", 4),
                                ],
                            }
                        ],
                    }
                ]
            }
        },
    )
    result = expect("minecraft:blocks/pitcher_crop", load([pack]))
    assert result.per_item == {"minecraft:pitcher_plant": 1.0}
    assert "policy:age=4" in result.assumptions



def test_group_gives_all_children(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            {
                                "type": "minecraft:group",
                                "children": [item("minecraft:a"), item("minecraft:b")],
                            }
                        ],
                    }
                ]
            }
        },
    )
    tables = load([pack])
    result = expect("minecraft:chests/t", tables)
    assert result.per_item["minecraft:a"] == pytest.approx(1.0)
    assert result.per_item["minecraft:b"] == pytest.approx(1.0)


def test_nested_table_is_followed(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/outer": {
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [{"type": "minecraft:loot_table", "name": "minecraft:chests/inner"}],
                    }
                ]
            },
            "chests/inner": {"pools": [{"rolls": 2, "entries": [item("minecraft:gold")]}]},
        },
    )
    tables = load([pack])
    assert expect("minecraft:chests/outer", tables).per_item["minecraft:gold"] == pytest.approx(2.0)


def test_empty_and_dynamic_are_reported(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            {"type": "minecraft:empty"},
                            {"type": "minecraft:dynamic", "name": "minecraft:shulker_box"},
                        ],
                    }
                ]
            }
        },
    )
    tables = load([pack])
    result = expect("minecraft:chests/t", tables)
    assert result.total_items == 0
    assert any("dynamic" in text for text in result.unsupported)


def test_pack_override_wins(tmp_path: Path) -> None:
    vanilla = write_pack(
        tmp_path / "vanilla",
        {"chests/t": {"pools": [{"rolls": 1, "entries": [item("minecraft:a")]}]}},
    )
    pack = write_pack(
        tmp_path / "pack",
        {"chests/t": {"pools": [{"rolls": 5, "entries": [item("minecraft:b")]}]}},
    )
    tables = load([vanilla, pack])
    result = expect("minecraft:chests/t", tables)
    assert result.per_item["minecraft:b"] == pytest.approx(5.0)
    assert "minecraft:a" not in result.per_item
    assert str(pack) in str(tables.sources["minecraft:chests/t"])


def test_missing_table_raises(tmp_path: Path) -> None:
    pack = write_pack(tmp_path / "pack", {"chests/t": {"pools": []}})
    tables = load([pack])
    with pytest.raises(LootTableError):
        expect("minecraft:chests/absent", tables)


def test_empty_pack_raises(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(LootTableError):
        load([empty])


def test_probability_at_least_once() -> None:
    assert probability_at_least_once(0.1, 0) == 0.0
    assert probability_at_least_once(0.0, 10) == 0.0
    assert probability_at_least_once(0.1, 10) == pytest.approx(1 - 0.3679, abs=1e-3)


def _mini_enchant_catalog() -> EnchantmentCatalog:
    defs = {
        "minecraft:silk": EnchantmentDef(
            id="minecraft:silk",
            weight=1,
            max_level=1,
            min_cost_base=0,
            min_cost_per_level=0,
            max_cost_base=100,
            max_cost_per_level=0,
            anvil_cost=1,
            supported_items=frozenset({"minecraft:pick"}),
            primary_items=None,
            exclusive_set=frozenset(),
        ),
        "minecraft:other": EnchantmentDef(
            id="minecraft:other",
            weight=1,
            max_level=1,
            min_cost_base=0,
            min_cost_per_level=0,
            max_cost_base=100,
            max_cost_per_level=0,
            anvil_cost=1,
            supported_items=frozenset({"minecraft:pick"}),
            primary_items=None,
            exclusive_set=frozenset(),
        ),
    }
    tags = TagSet(
        by_registry={
            "minecraft:enchantment": {
                "minecraft:pool": ("minecraft:silk", "minecraft:other"),
            }
        }
    )
    return EnchantmentCatalog(defs=defs, enchantable={"minecraft:book": 1}, tags=tags)


def test_enchant_randomly_records_variants_and_converts_books(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            item(
                                "minecraft:pick",
                                functions=[
                                    {
                                        "function": "enchant_randomly",
                                        "options": "#minecraft:pool",
                                    }
                                ],
                            )
                        ],
                    },
                    {
                        "rolls": 1,
                        "entries": [
                            item(
                                "minecraft:book",
                                functions=[
                                    {
                                        "function": "enchant_randomly",
                                        "options": "#minecraft:pool",
                                    }
                                ],
                            )
                        ],
                    },
                ]
            }
        },
    )
    tables = load([pack])
    catalog = _mini_enchant_catalog()
    result = expect("minecraft:chests/t", tables, enchants=catalog)
    # 书被转换成附魔书，不再计成普通书。
    assert result.per_item["minecraft:enchanted_book"] == pytest.approx(1.0)
    assert "minecraft:book" not in result.per_item
    assert result.per_item["minecraft:pick"] == pytest.approx(1.0)
    # 附魔变体按候选池均分：每个物品各 1/2 概率带 silk。
    assert result.enchanted["minecraft:pick"]["minecraft:silk"] == pytest.approx(0.5)
    assert result.enchanted["minecraft:enchanted_book"]["minecraft:silk"] == pytest.approx(0.5)
    # 不给附魔目录时保持旧口径（只算普通书）。
    plain = expect("minecraft:chests/t", tables)
    assert plain.per_item["minecraft:book"] == pytest.approx(1.0)
    assert not plain.enchanted


def test_entity_damage_source_conditions_are_not_neutral(tmp_path: Path) -> None:
    """实体表的 `damage_source_properties` 不是恒成立；并且不成立的条目不占权重。"""
    pack = write_pack(
        tmp_path / "pack",
        {
            "entities/test_mob": {
                "type": "minecraft:entity",
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            item(
                                "minecraft:ordinary",
                                condition={
                                    "type": "minecraft:inverted",
                                    "term": {
                                        "type": "minecraft:damage_source_properties",
                                        "predicate": {
                                            "source_entity": {
                                                "minecraft:entity_type": "minecraft:frog"
                                            }
                                        },
                                    },
                                },
                            ),
                            item(
                                "minecraft:frog_drop",
                                condition={
                                    "type": "minecraft:damage_source_properties",
                                    "predicate": {
                                        "source_entity": {
                                            "minecraft:entity_type": "minecraft:frog"
                                        }
                                    },
                                },
                            ),
                        ],
                    }
                ],
            }
        },
    )
    result = expect("minecraft:entities/test_mob", load([pack]))
    # 普通击杀只命中 inverted 分支；如果 frog_drop 仍按 1.0 占权重，
    # 两条各 1/2 会把 ordinary 压到 0.5。
    assert result.per_item["minecraft:ordinary"] == pytest.approx(1.0)
    assert "minecraft:frog_drop" not in result.per_item
    assert any(
        "damage_source_properties" in text for text in result.unsupported
    ), "忽略的伤害来源条件必须记账"


def test_entity_pool_damage_source_condition_zeroes_pool(tmp_path: Path) -> None:
    """池级 `damage_source_properties` 同理：普通击杀拿不到该池。"""
    pack = write_pack(
        tmp_path / "pack",
        {
            "entities/test_mob": {
                "type": "minecraft:entity",
                "pools": [
                    {"rolls": 1, "entries": [item("minecraft:normal_drop")]},
                    {
                        "rolls": 1,
                        "condition": {
                            "type": "minecraft:damage_source_properties",
                            "predicate": {
                                "direct_entity": {
                                    "minecraft:entity_type": "minecraft:fireball"
                                }
                            },
                        },
                        "entries": [item("minecraft:special_drop")],
                    },
                ],
            }
        },
    )
    result = expect("minecraft:entities/test_mob", load([pack]))
    assert result.per_item["minecraft:normal_drop"] == pytest.approx(1.0)
    assert "minecraft:special_drop" not in result.per_item
    assert any("damage_source_properties" in text for text in result.unsupported)


def test_chest_damage_source_condition_stays_neutral(tmp_path: Path) -> None:
    """箱子表不受击杀上下文影响，仍是中性条件（不破坏既有宝箱期望）。"""
    pack = write_pack(
        tmp_path / "pack",
        {
            "chests/t": {
                "pools": [
                    {
                        "rolls": 1,
                        "condition": {
                            "type": "minecraft:damage_source_properties",
                            "predicate": {
                                "source_entity": {
                                    "minecraft:entity_type": "minecraft:frog"
                                }
                            },
                        },
                        "entries": [item("minecraft:loot")],
                    }
                ]
            }
        },
    )
    result = expect("minecraft:chests/t", load([pack]))
    assert result.per_item["minecraft:loot"] == pytest.approx(1.0)
    assert not result.unsupported


def test_stacked_layers_are_mutually_exclusive(tmp_path: Path) -> None:
    """雪层按 1 层算，不能把 1～3 层的产出加在一起；`inverted` 的条件可以是字符串。"""

    def layer(name: str, count: int) -> dict:
        return item(
            name,
            condition={
                "type": "minecraft:match_block",
                "blocks": "minecraft:snow",
                "state": {"layers": str(count)},
            },
            modifier={"type": "minecraft:set_count", "count": count},
        )

    pack = write_pack(
        tmp_path / "pack",
        {
            "blocks/snow": {
                "type": "minecraft:block",
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            {
                                "type": "minecraft:alternatives",
                                "children": [
                                    {
                                        "type": "minecraft:alternatives",
                                        "condition": {
                                            "type": "minecraft:inverted",
                                            "term": "minecraft:tool/can_silk_touch",
                                        },
                                        "children": [layer("minecraft:snowball", n) for n in (1, 2, 3)],
                                    },
                                    {
                                        "type": "minecraft:alternatives",
                                        "children": [layer("minecraft:snow", n) for n in (1, 2, 3)],
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        },
    )
    tables = load([pack])
    assert expect("minecraft:blocks/snow", tables).per_item == {"minecraft:snow": 1.0}
    bare = expect("minecraft:blocks/snow", tables, tool_probability=0.0)
    assert bare.per_item == {"minecraft:snowball": 1.0}
    assert not bare.unsupported


def test_mature_wheat_drops_extra_seeds_without_fortune(tmp_path: Path) -> None:
    """成熟小麦：小麦 1 个；种子 1 + 3 次 4/7 的抽取 = 2.71，没有时运也一样。"""
    mature = {
        "type": "minecraft:match_block",
        "blocks": "minecraft:wheat",
        "state": {"age": "7"},
    }
    bonus = {
        "type": "minecraft:apply_bonus",
        "enchantment": "minecraft:fortune",
        "formula": "minecraft:binomial_with_bonus_count",
        "parameters": {"extra": 3, "probability": 4 / 7},
    }
    pack = write_pack(
        tmp_path / "pack",
        {
            "blocks/wheat": {
                "type": "minecraft:block",
                "pools": [
                    {
                        "rolls": 1,
                        "entries": [
                            {
                                "type": "minecraft:alternatives",
                                "children": [
                                    item("minecraft:wheat", condition=mature),
                                    item("minecraft:wheat_seeds"),
                                ],
                            }
                        ],
                    },
                    {
                        "rolls": 1,
                        "condition": mature,
                        "entries": [item("minecraft:wheat_seeds", modifier=[bonus])],
                    },
                ],
            }
        },
    )
    result = expect("minecraft:blocks/wheat", load([pack]))
    assert result.per_item["minecraft:wheat"] == pytest.approx(1.0)
    assert result.per_item["minecraft:wheat_seeds"] == pytest.approx(1 + 12 / 7)
    assert result.variance["minecraft:wheat_seeds"] == pytest.approx(3 * 4 / 7 * 3 / 7)
