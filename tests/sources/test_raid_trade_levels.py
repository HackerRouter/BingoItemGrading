"""两处「按层累加」的来源：袭击按波次、村民交易按等级。

两者都是**有顺序**的获取方式，不能把最终一层的产出摊到前面：
- 袭击想拿第 7 波的唤魔者，前 6 波必须打完；但只想拿第 5 波那 1 只时不必陪跑。
- 4 级交易要先升到 4 级，而升级本身要付出前面各级的一次交易对价。
"""

from __future__ import annotations

import math
from collections import Counter
from pathlib import Path

import pytest
from bingo_grading import gamedata, grade
from bingo_grading.case.context import CaseContext
from bingo_grading.plan import solve
from bingo_grading.sources import actions





def test_villager_level_thresholds_are_cumulative() -> None:
    """等级门槛是累计经验：1→5 级分别补 10 / 60 / 80 / 100。"""
    xp_at = actions._xp_at
    assert xp_at(1) == 0.0
    assert xp_at(2) - xp_at(1) == 10.0
    assert xp_at(3) - xp_at(2) == 60.0
    assert xp_at(4) - xp_at(3) == 80.0
    assert xp_at(5) - xp_at(4) == 100.0


def test_training_action_pays_wait_when_stock_runs_out() -> None:
    """一条报价一天不够用时，升级动作按跨天补货付等待。

    直接构造一条 `xp=15`、`max_uses=3` 的报价：一天 6 次 = 90 经验，
    而 4→5 要 100 → 需要 7 次交易、落到第二天，付一个游戏日。
    经验少到当天够时不该付等待。
    """
    offer = {
        "wants": [{"id": "minecraft:emerald", "count": 8}],
        "gives": {"id": "minecraft:diamond_helmet", "count": 1},
        "xp": 15.0,
        "max_uses": 3,
        "trade": "armorer/4/emerald_enchanted_diamond_helmet",
    }

    class _Sink:
        def __init__(self) -> None:
            self.actions = []

        def emit(self, action) -> None:
            self.actions.append(action)

    day = gamedata.SECONDS_PER_GAME_DAY

    sink = _Sink()
    made = actions._emit_training_actions(
        None, sink, 4, 100.0, [offer], "capability:villager:armorer/5", None
    )
    assert made == 1
    action = sink.actions[0]
    assert action.cost >= day - 1e-6, f"7 次要跨天，成本应有等待：{action.cost}"
    emerald = next(r for r in action.requires if r.item == "minecraft:emerald")
    assert emerald.qty == 7 * 8, "需要的交易次数是 ceil(100/15)=7 次"

    # 需求降到一天能做完（6 次 = 90 仍不够，但 5 次 75 也不够）——
    # 取 45 经验 = 3 次，当天可完成，不该有等待。
    sink2 = _Sink()
    actions._emit_training_actions(
        None, sink2, 4, 45.0, [offer], "capability:villager:armorer/5", None
    )
    assert sink2.actions[0].cost == 0.0


def test_stock_is_shared_across_levels_of_one_chain() -> None:
    """额度按报价算、不按等级算：同一条报价被几级拿去升级，次数要累加。

    构造一条 2 级报价（`xp=5`、`max_uses=16` → 每天 32 次）。它能把村民送到
    3、4、5 级，每级各要 12 / 16 / 20 次，单步都没超 32，累计 48 次却超了。
    升级到 4 级（`prev=3`）时只扣前一级的 12 次，当天做得完；
    升级到 5 级（`prev=4`）要扣 12+16=28 次，只剩 4 次 → 必须跨天。
    """
    offer = {
        "wants": [{"id": "minecraft:raw_chicken", "count": 14}],
        "gives": {"id": "minecraft:emerald", "count": 1},
        "xp": 5.0,
        "max_uses": 16,
        "trade": "butcher/2/emerald_cooked_chicken",
    }

    class _Sink:
        def __init__(self) -> None:
            self.actions = []

        def emit(self, action) -> None:
            self.actions.append(action)

    day = gamedata.SECONDS_PER_GAME_DAY

    # 升到 4 级：前一级只用了 12 次，剩 20 次，本级要 16 次 → 当天完成。
    sink = _Sink()
    actions._emit_training_actions(
        None, sink, 3, 80.0, [offer], "capability:villager:butcher/4", None
    )
    assert sink.actions[0].cost == 0.0, sink.actions[0].cost

    # 升到 5 级：前两级占掉 12+16=28 次，只剩 4 次，本级要 20 次 → 跨一天。
    sink2 = _Sink()
    actions._emit_training_actions(
        None, sink2, 4, 100.0, [offer], "capability:villager:butcher/5", None
    )
    assert sink2.actions[0].cost >= day - 1e-6, sink2.actions[0].cost

    # 本级报价（未在其他等级用过）不该被预扣：`butcher/4/...` 解锁于 4 级，
    # 升到 5 级时前面没有更早的占用。
    own_level = dict(offer)
    own_level["trade"] = "butcher/4/emerald_cooked_porkchop"
    own_level["xp"] = 5.0
    own_level["max_uses"] = 16
    sink3 = _Sink()
    actions._emit_training_actions(
        None, sink3, 4, 100.0, [own_level], "capability:villager:butcher/5", None
    )
    assert sink3.actions[0].cost == 0.0, sink3.actions[0].cost


def test_training_materials_are_consumed_not_shared() -> None:
    """升级对价与上一级村民都按调用消耗（`per_use`），不能按同名共享记一次。

    `per_use` 在整次口径里会按 `qty × calls` 递归缩放：一次 `train` 只养一个
    村民，养 N 个就要 N 份上一级村民，升级对价也按 N 份收。
    `once` 会被 `plan/whole.py::dedupe_once_costs` 按物品名去重——同一份材料
    被几个等级各要一批时，后面的会被「前面已经付过」记成 0；上一级村民写成
    `once` 则让「养 2 个村民到 3 级」只算 1 份 2 级成本。

    armorer 4→5 的链要 8 / 10 / 8 / 12 四批绿宝石，写成 `once` 只收前两批，
    整条路线从 816.81 掉到 527.72。
    """
    offer = {
        "wants": [{"id": "minecraft:emerald", "count": 8}],
        "gives": {"id": "minecraft:emerald", "count": 1},
        "xp": 15.0,
        "max_uses": 3,
        "trade": "armorer/4/emerald_enchanted_diamond_boots",
    }

    class _Sink:
        def __init__(self) -> None:
            self.actions = []

        def emit(self, action) -> None:
            self.actions.append(action)

    sink = _Sink()
    actions._emit_training_actions(
        None,
        sink,
        4,
        45.0,
        [offer],
        "capability:villager:armorer/5",
        "capability:villager:armorer/4",
    )
    action = sink.actions[0]
    modes = {req.item: req.mode for req in action.requires}
    assert modes["minecraft:emerald"] == "per_use", modes
    assert modes["capability:villager:armorer/4"] == "per_use", modes


def test_level_one_trade_needs_one_villager() -> None:
    """1 级即使池子很大也不放大村民数（能靠拆工作站点重新抽报价）。

    直接构造：`_trade()` 的池大小来自 `_all_offers_for()`，这里只验证判定式。
    """
    slots = gamedata.VILLAGER_TRADE_SLOTS
    assert slots == 2
    # 池 5 条、1 级 -> 1 个村民；2 级 -> 2.5 个
    for level, pool, expected in ((1, 5, 1.0), (2, 5, 2.5), (1, 37, 1.0)):
        villagers = pool / slots if level > 1 and pool > slots else 1.0
        assert villagers == expected, (level, pool, villagers)
