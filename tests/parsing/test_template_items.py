"""模板物品站点：采集侧 basename 与解析侧相对路径要对齐。"""

from __future__ import annotations

from bingo_grading.sources.template_items import Site, TemplateItems


def test_sites_match_basename_when_collector_drops_prefix() -> None:
    """采集侧只给 `1x1_b5`、解析侧给 `woodland_mansion/1x1_b5` 时仍能匹配。"""
    items = TemplateItems(
        structures={"minecraft:mansion": {"1x1_b5": 0.5}},
        refs={
            "minecraft:chest": {
                "minecraft:allium": {"woodland_mansion/1x1_b5": 8.0}
            }
        },
    )
    assert items.sites("minecraft:chest", "minecraft:allium") == (
        Site("minecraft:mansion", 4.0),
    )


def test_sites_do_not_guess_ambiguous_basenames() -> None:
    """同一结构里有两个同名 basename 时不猜。"""
    items = TemplateItems(
        structures={
            "minecraft:trial_chambers": {
                "trial_chambers/a/chest": 1.0,
                "trial_chambers/b/chest": 1.0,
            }
        },
        refs={
            "minecraft:chest": {
                "minecraft:allium": {"elsewhere/chest": 1.0}
            }
        },
    )
    assert items.sites("minecraft:chest", "minecraft:allium") == ()
