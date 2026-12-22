"""provenance join：`action.source` 里带 subject 的来源族要到上游数据里查得到。

TODO §5.1 的判据一（来源族已登记）与判据二（subject 存在）。
无 subject 的族仍受 `Action.__post_init__` 的族校验与 `ACTION_SOURCE_FAMILIES`
约束（判据一）。

已覆盖的带 subject 族：

| 族 | subject 形状 | 数据面 |
|---|---|---|
| `recipe` | `minecraft:<item>` | 上游 recipe 事实的产出集 |
| `mob_spawn` | `minecraft:<mob>`（另见 `SPECIAL_SPAWNS`） | 统计 `mob_spawn.subject` |
| `loot_expectation` | `minecraft:<subject>` | 统计 `loot_expectation.subject` |
| `trade_offer` | `<profession>/<level>` | 统计 `trade_offer.subject`（带命名空间） |
| `mining` | `minecraft:<block>` | 统计 `ore_density` ∪ `block_density` |
| `block_density:search` | `minecraft:<block>` | 统计 `ore_density` ∪ `block_density` |
| `block_exposure:cave` | `minecraft:<block>` | 统计 `block_exposure.subject` |
| `ore_exposure:cave` | `minecraft:<block>` | 统计 `ore_exposure.subject` |
| `structure_content:blocks_per_start` | `minecraft:<block>` | 统计 `structure_content.blocks_per_start` 键（含挂墙别名）∪ 模板 `item_refs[].holder` |
| `graph:transmutes:<family>` | `minecraft:<item>` | 上游 `graph.json` 的 `transmutes` 边产物 |

依赖落盘动作图 `build/26.3/actions.jsonl`、统计快照与上游 recipe 事实。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bingo_grading import loot_alias, paths
from bingo_grading.case.context import CaseContext
from bingo_grading.sources import actionsets
from bingo_grading.sources.actions import transmute
from bingo_grading.sources.actions.mobs import SPECIAL_SPAWNS
from bingo_grading.sources.constants import ACTION_SOURCE_FAMILIES, source_families

from .._support import PACK, UPSTREAM, requires

ROOT = Path(__file__).resolve().parents[2]
GRAPH = actionsets.default_path(PACK)
SNAPSHOT = ROOT / "data" / "stats" / PACK
RECIPE_FACTS = UPSTREAM / "recipe-analysis" / "facts" / "recipe.jsonl"
TEMPLATE_FACTS = UPSTREAM / "recipe-analysis" / "facts" / "template.jsonl"

needs_graph = requires(
    GRAPH.exists()
    and (SNAPSHOT / "facts.jsonl").exists()
    and RECIPE_FACTS.exists(),
    f"需要落盘动作图 {GRAPH}、统计快照 {SNAPSHOT} 与上游配方事实 {RECIPE_FACTS}",
)


@pytest.fixture(scope="module")
def graph():
    return actionsets.read(GRAPH)


@needs_graph
def test_every_action_source_family_is_registered(graph) -> None:
    """落盘动作图里每个动作的来源族都必须在登记表里。"""
    unknown = sorted(
        {
            family
            for action in graph.actionset.actions
            for family in source_families(action.source)
            if family not in ACTION_SOURCE_FAMILIES
        }
    )
    assert not unknown, f"未登记的来源族：{unknown}"


def _bare(name: str) -> str:
    return name.removeprefix("minecraft:")


def _join_target(head: str, rest: str) -> tuple[str, str] | None:
    """把一段来源拆成 `(数据面键, subject)`；`None` = 这一形态不在 join 范围。

    带子类型的族保留「<族>:<子类型>」作为数据面键，subject 是最后一段：
    `block_density:search:<block>`、`block_exposure:cave:<block>`、
    `ore_exposure:cave:<block>`、`structure_content:blocks_per_start:<block>`。
    `graph:transmutes:<family>:<item>` 的 family 不含冒号，item 是产物物品。
    """
    if head in {"recipe", "mob_spawn", "loot_expectation", "trade_offer"}:
        return head, rest
    if head == "mining":
        return "mining", rest
    if head in ("block_exposure", "ore_exposure") and rest.startswith("cave:"):
        return f"{head}:cave", rest[len("cave:"):]
    if head == "block_density" and rest.startswith("search:"):
        return "block_density:search", rest[len("search:"):]
    if head == "structure_content" and rest.startswith("blocks_per_start:"):
        return "structure_content:blocks_per_start", rest[len("blocks_per_start:"):]
    if head == "graph" and rest.startswith("transmutes:"):
        _, _, product = rest[len("transmutes:"):].partition(":")
        if product:
            return "graph:transmutes", product
    return None


def _structure_block_subjects(ctx: CaseContext) -> set[str]:
    """`structure_content:blocks_per_start:<block>` 的数据面。

    `blocks_per_start` 的键是挂墙/本体形态（`dragon_wall_head`），而动作里的
    方块是本体名（`dragon_head`），所以把 `loot_alias` 的两个方向都并进来。
    `bind:` 动作的容器（`decorated_pot` 等）来自模板 `item_refs`，一并收 holder。
    """
    subjects: set[str] = set()
    for row in ctx.store.of_type("structure_content"):
        subjects.update(row.value.get("blocks_per_start") or {})
    for base, variants in loot_alias.load(PACK).items():
        subjects.add(base)
        subjects.update(variants)
    if TEMPLATE_FACTS.exists():
        for line in TEMPLATE_FACTS.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            payload = json.loads(line).get("payload") or {}
            for ref in payload.get("item_refs") or []:
                holder = ref.get("holder")
                if isinstance(holder, str):
                    subjects.add(holder)
    return subjects


@needs_graph
def test_subject_bearing_sources_exist_in_upstream(graph, ctx: CaseContext) -> None:
    """带 subject 的来源族：subject 必须在对应数据面里存在。

    数据面见模块 docstring 的表。subject 在统计里带 `minecraft:` 前缀、在
    `action.source` 里有的带有的不带，所以双方统一剥掉 `minecraft:` 前缀后再比较。
    `mob_spawn` 的例外是 `sources/actions/mobs.py::SPECIAL_SPAWNS`（幻翼靠玩家不睡
    触发，不在任何群系/结构刷怪表里）。
    """

    def stats_subjects(*stat_types: str) -> set[str]:
        return {
            _bare(row.subject)
            for stat_type in stat_types
            for row in ctx.store.of_type(stat_type)
        }

    graph_json = Path(paths.recipe_analysis(PACK).path) / "graph.json"
    transmute_products = (
        {_bare(name) for name in transmute._transmute_rules(str(graph_json))}
        if graph_json.exists()
        else set()
    )

    pools = {
        "recipe": {_bare(name) for name in ctx.recipe_outputs(pack=ctx.pack_version())},
        "mob_spawn": {_bare(row.subject) for row in ctx.store.of_type("mob_spawn")}
        | {_bare(name) for name in SPECIAL_SPAWNS},
        "loot_expectation": {
            _bare(row.subject) for row in ctx.store.of_type("loot_expectation")
        },
        "trade_offer": {
            _bare(row.subject) for row in ctx.store.of_type("trade_offer")
        },
        "mining": stats_subjects("ore_density", "block_density"),
        "block_density:search": stats_subjects("ore_density", "block_density"),
        "block_exposure:cave": stats_subjects("block_exposure"),
        "ore_exposure:cave": stats_subjects("ore_exposure"),
        "structure_content:blocks_per_start": {
            _bare(name) for name in _structure_block_subjects(ctx)
        },
        "graph:transmutes": transmute_products,
    }

    problems: list[str] = []
    checked: set[tuple[str, str]] = set()
    for action in graph.actionset.actions:
        for part in action.source.split("+"):
            head, sep, rest = part.partition(":")
            if not sep or not rest:
                continue
            target = _join_target(head, rest)
            if target is None:
                continue
            pool_name, subject = target
            key = (pool_name, _bare(subject))
            if key in checked:
                continue
            checked.add(key)
            if _bare(subject) not in pools[pool_name]:
                problems.append(f"{action.action_id}: source={action.source!r}")
    assert not problems, (
        "来源 subject 在上游数据里找不到：\n" + "\n".join(problems[:20])
    )
