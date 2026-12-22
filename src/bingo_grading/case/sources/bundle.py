"""通用装配：动作包、秒→TU、确定性转换、能力站点。"""

from __future__ import annotations


from dataclasses import dataclass, field
from bingo_grading import gamedata, units
from bingo_grading.case.context import CaseContext, Sourced
from bingo_grading.plan import Action, ActionSet, Requirement
from bingo_grading.plan.actions import MODE_ONCE, MODE_PER_USE
from bingo_grading.sources.constructs import SMELT_FUEL




@dataclass
class ActionBundle:
    """一个目标的动作集 + 拼装过程中的说明。

    动作工厂（`case/sources/*`）与自动入口（`sources/actions/`）都返回这个类型，
    CLI 与测试口径统一。`extras` 放各来源族特有的诊断（例如门框匹配明细），
    不污染公共字段。
    """

    label: str
    actions: list[Action] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    provenance: dict[str, Sourced] = field(default_factory=dict)
    extras: dict[str, object] = field(default_factory=dict)

    def add(self, *actions: Action | None) -> None:
        for action in actions:
            if action is not None:
                self.actions.append(action)

    def actionset(self) -> ActionSet:
        return ActionSet(label=self.label, actions=tuple(self.actions))

    def note(self, text: str) -> None:
        self.assumptions.append(text)

    def record(self, key: str, sourced: Sourced) -> None:
        self.provenance[key] = sourced




def seconds(value: float) -> float:
    """秒 → TU。案例里的耗时常量一律走这里，避免各处各写一遍除法。"""
    return value / units.SECONDS_PER_TU


def craft_seconds(
    *,
    serializer: str = "",
    station: str | None = None,
    slot_qty: tuple[float, ...] = (),
) -> float:
    """合成一次的手工耗时（秒）：2×2 背包合成与 3×3 工作台分开算。

    有形状配方是否超出 2×2 由 DatapackCanon 的 `pattern_needs_table`
    按图案尺寸判定（超了会把 `station` 写成 `minecraft:crafting_table`）；
    无序配方按原料格数（`sum(slot_qty)`）判定，超过 4 格才需要工作台。
    其它工序（切石机 / 锻造台 / 酿造等）沿用 3×3 的耗时。
    """
    if station == "minecraft:crafting_table":
        return gamedata.CRAFT_SECONDS_TABLE
    if serializer == "minecraft:crafting_shaped":
        return gamedata.CRAFT_SECONDS_HAND
    if serializer == "minecraft:crafting_shapeless":
        if sum(slot_qty) > 4:
            return gamedata.CRAFT_SECONDS_TABLE
        return gamedata.CRAFT_SECONDS_HAND
    return gamedata.CRAFT_SECONDS_TABLE




# ---------------------------------------------------------------- 合成 / 熔炼


def craft(
    bundle: ActionBundle,
    *,
    action_id: str,
    yields: dict[str, float],
    inputs: dict[str, float],
    cost: float = 0.0,
    label: str = "",
    source: str = "crafting",
) -> Action:
    """一条确定性转换（配方、拆解、熔炼的固定部分）。"""
    item = max(yields, key=lambda name: yields[name])
    return Action(
        action_id=action_id,
        item=item,
        cost=cost,
        yields=dict(yields),
        requires=tuple(
            Requirement(name, amount, MODE_PER_USE) for name, amount in inputs.items()
        ),
        label=label or f"{action_id}",
        source=source,
    )




_COOK_LABELS: dict[str, str] = {
    "minecraft:smelting": "熔炼",
    "minecraft:blasting": "高炉熔炼",
    "minecraft:smoking": "烟熏",
    "minecraft:campfire_cooking": "营火烹饪",
}


def smelt(
    bundle: ActionBundle,
    ctx: CaseContext,
    *,
    item: str,
    raw: str,
    batch: float = 1.0,
    action_id: str | None = None,
    dimension: str | None = None,
    serializer: str = "minecraft:smelting",
    station: str | None = None,
) -> Action:
    """烹饪：`batch` 个原料 → `batch` 个成品。

    成本只含烹饪时间（按 `serializer` 取 `gamedata.COOK_SECONDS`）；燃料是
    `per_use` 消耗品 `capability:smelt_fuel`（一次烹饪一份），由
    `sources/constructs.py` 里各可燃物的构造产出，求解器会按最便宜的燃料
    （煤 / 木炭 / 木板 / 木棍 / 竹子…）定价。营火不消耗燃料。
    高炉 / 烟熏炉 / 营火按 `station` 挂 `once` 站点前置。
    """
    cost, notes = ctx.smelt(batch, serializer=serializer, dimension=dimension)
    bundle.assumptions.extend(notes)
    bundle.record(action_id or f"smelt:{item}", cost)
    requires: list[Requirement] = [Requirement(raw, batch, MODE_PER_USE)]
    if serializer in gamedata.COOK_FUEL_SERIALIZERS:
        requires.append(Requirement(SMELT_FUEL, batch, MODE_PER_USE))
    if serializer in gamedata.COOK_STATION_SERIALIZERS:
        if station:
            requires.append(Requirement(station, 1.0, MODE_ONCE))
        else:
            bundle.note(f"{serializer} 缺站点信息：未挂站点前置")
    return Action(
        action_id=action_id or f"smelt:{item}",
        item=item,
        cost=cost.value,
        yields={item: batch},
        requires=tuple(requires),
        label=f"{_COOK_LABELS.get(serializer, '烹饪')} {batch:g} 个 {raw}",
        source=f"smelt:{item}",
    )




# ---------------------------------------------------------------- 能力（站点）


def capability(
    bundle: ActionBundle,
    *,
    name: str,
    cost: float,
    label: str,
    source: str,
    requires: tuple[Requirement, ...] = (),
) -> Action:
    """一个「去过就行、不用消耗」的站点或状态。"""
    return Action(
        action_id=f"travel:{name}",
        item=name,
        cost=cost,
        yields={name: 1.0},
        requires=requires,
        label=label,
        source=source,
    )




def need(item: str, qty: float = 1.0, *, once: bool = True) -> Requirement:
    return Requirement(item, qty, MODE_ONCE if once else MODE_PER_USE)
