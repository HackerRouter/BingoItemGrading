"""刷怪与交易：权重、袭击、村民报价。"""

from __future__ import annotations

from dataclasses import dataclass

from bingo_grading.sources import template_items
from .model import _structure_maps


@dataclass(frozen=True)
class SpawnRoute:
    """结构刷怪表里的一条来源。"""

    structure_set: str
    hosts: dict[str, float]
    """`{变体: 一处里有这个来源的机率}`；空 = 说不清是哪个变体。"""

    weight: float
    total: float
    category: str
    is_spawner: bool
    """写在结构模板里的是刷怪笼，按刷怪笼的节奏刷；其余是区域自然刷怪。"""


class MobsMixin:
    def mob_spawn_weights(self, holder: str) -> tuple[dict[str, dict], str] | None:
        """某个 holder 的刷怪规则：`({entity: value}, 出处)`。

        `holder` 是 RA 刷怪表里的原始键，形如 `structure:minecraft:fortress`
        或 `biome:minecraft:badlands`（列表见 `spawn_tables.jsonl`）。

        返回的是**静态规则**（`weight` / `count_min` / `count_max` / `wave`），
        不是实测密度。要算「一趟遇到几只」，得再乘现场停留时间；
        密度口径请用 `mob_density`，两者不要混。

        raid 类没有 `weight`，只有 `wave` 与 `count_*`，此处按整场聚合返回。
        """
        rows = self._mob_spawn_index().get(holder)
        if not rows:
            return None
        return dict(rows), f"mob_spawn:{holder}"


    def _mob_spawn_index(self) -> dict[str, dict[str, dict]]:
        """`{holder: {entity: value}}`，懒构建（全表 850 行，只扫一次）。"""
        cached = self._mob_spawn_cache.get("index")
        if cached is not None:
            return cached
        index: dict[str, dict[str, dict]] = {}
        for row in self.store.of_type("mob_spawn"):
            condition = (row.condition or "").strip()
            if not condition.startswith("holder="):
                continue
            index.setdefault(condition[len("holder=") :], {})[row.subject] = dict(row.value)
        self._mob_spawn_cache["index"] = index
        return index


    def structure_spawn_routes(self, mob: str) -> list[SpawnRoute]:
        """结构刷怪表里的每一条来源，机率高的在前。

        同一集合可以有几条，路程各不相同：岩浆怪在要塞占 11%，到要塞就行；在堡垒遗迹
        的宝藏室占 100%，但先要找到有宝藏室的那一处。
        """
        mob_name = mob.split(":", 1)[-1]
        maps = _structure_maps(self.pack_version())
        variant_to_set = {
            variant: set_id for set_id, variants in maps.members for variant in variants
        }
        out: list[SpawnRoute] = []
        for holder, rows in sorted(self._mob_spawn_index().items()):
            kind, _, name = holder.partition(":")
            if kind not in ("structure", "structure_template") or not name:
                continue
            target = next(
                (value for entity, value in rows.items() if entity.split(":", 1)[-1] == mob_name),
                None,
            )
            weight = target.get("weight") if target else None
            if not isinstance(weight, (int, float)) or weight <= 0:
                continue
            category = str(target.get("category") or "")
            total = sum(
                float(value["weight"])
                for value in rows.values()
                if str(value.get("category") or "") == category
                and isinstance(value.get("weight"), (int, float))
                and value["weight"] > 0
            )
            if kind == "structure":
                set_id = variant_to_set.get(name, name)
                hosts = {name: 1.0} if name in variant_to_set else {}
            else:
                set_id = maps.set_for_template(name) or name
                hosts = self._template_hosts(name, maps.members_of(set_id))
            out.append(
                SpawnRoute(set_id, hosts, float(weight), total, category, kind == "structure_template")
            )
        return sorted(out, key=lambda route: -route.weight / route.total)


    def _template_hosts(self, template: str, members: tuple[str, ...]) -> dict[str, float]:
        """某个模板出现在哪几个变体里：`{变体: 一处里有的机率}`。

        采样里没碰到这个模板时说不清机率，按首段同名的变体处处都有计（偏近）；
        连变体也认不出就返回空（= 都算）。
        """
        table = template_items.load(self.pack_version())
        found = {
            member: min(1.0, table.per_start(member, template))
            for member in members
            if table.per_start(member, template) > 0
        }
        if found:
            return found
        head = (template.partition("/structure/")[2] or template.rpartition(":")[2]).split("/", 1)[0]
        return {
            member: 1.0 for member in members if member.rpartition(":")[2].startswith(head)
        }


    def structure_spawn_weights(
        self, mob: str
    ) -> list[tuple[str, float, float, str]]:
        """结构刷怪表里出现在哪些结构：`[(结构集合, 权重, 同类别权重和, 类别)]`。

        只算 `structure:` / `structure_template:` 两类 holder。权重是**结构内部**
        刷怪规则的相对值：在同类刷怪尝试里，刷到目标生物的机率是
        `weight / 同类别权重和`，所以想拿一只平均要打死倒数这么多只。

        同类别才求和是有原因的：`monster` 与 `creature` 走不同的刷怪上限，
        不共用一个名额池，混着算会把机率押低。
        """
        best: dict[str, tuple[str, float, float, str]] = {}
        # 同一集合有几条时只留机率最高的；各条的路程见 `structure_spawn_routes`。
        for route in self.structure_spawn_routes(mob):
            best.setdefault(
                route.structure_set,
                (route.structure_set, route.weight, route.total, route.category),
            )
        return list(best.values())


    def raid_spawns(
        self, mob: str
    ) -> list[tuple[str, dict, list[tuple[int, float]], list[tuple[int, float]]]]:
        """袭击里的这个生物：`[(holder, 规则, 每波总数, 每波目标数)]`。

        袭击是**事件**不是随机刷怪：不祥之瓶 + 村庄触发，按波次成批出怪。
        波次是**有顺序的**，想拿到第 7 波的东西就得把前 6 波也打完，
        所以这里返回逐波明细而不是整场合计——下游按「打到目标出现为止」累加。

        两个列表都是 `[(波号, 数量)]`，只含非零波，按波号升序。
        """
        mob_name = mob.split(":", 1)[-1]
        out: list[tuple[str, dict, list[tuple[int, float]], list[tuple[int, float]]]] = []
        for holder, rows in sorted(self._mob_spawn_index().items()):
            if not holder.startswith("raid:"):
                continue
            target = None
            for entity, value in rows.items():
                if entity.split(":", 1)[-1] == mob_name:
                    target = value
                    break
            if target is None:
                continue
            per_wave_target: list[tuple[int, float]] = []
            raw = target.get("wave_counts") or {}
            for key, amount in raw.items():
                if isinstance(amount, (int, float)) and amount > 0:
                    per_wave_target.append((int(key), float(amount)))
            per_wave_target.sort()
            if not per_wave_target:
                continue
            totals: dict[int, float] = {}
            for value in rows.values():
                for key, amount in (value.get("wave_counts") or {}).items():
                    if not isinstance(amount, (int, float)) or amount <= 0:
                        continue
                    wave = int(key)
                    totals[wave] = totals.get(wave, 0.0) + float(amount)
            per_wave_total = sorted(totals.items())
            out.append((holder, target, per_wave_total, per_wave_target))
        return out


    def trade_offers(
        self, profession: str, level: int | str
    ) -> tuple[list[dict], str] | None:
        """某职业某等级的全部报价：`(offers, 出处)`。

        同一等级可能有多条等价交易（农民 1 级有小麦/甜菜根/胡萝卜/马铃薯），
        这里原样返回，选哪条由调用方按代价决定。
        """
        subject = f"minecraft:{profession}/{level}"
        for row in self.store.of("trade_offer", subject):
            return list(row.value.get("offers") or []), f"trade_offer:{subject}"
        return None
