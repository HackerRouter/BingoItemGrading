"""provenance join：`action.source` 里带 subject 的来源族要到上游数据里查得到。

TODO §5.1 的判据一（来源族已登记）与判据二（subject 存在）。
无 subject 的族（还在补）不在 join 范围里，但它们仍受 `Action.__post_init__`
的族校验与 `ACTION_SOURCE_FAMILIES` 约束（判据一）。

依赖落盘动作图 `build/26.3/actions.jsonl`、统计快照与上游 recipe 事实。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bingo_grading.case.context import CaseContext
from bingo_grading.sources import actionsets
from bingo_grading.sources.actions.mobs import SPECIAL_SPAWNS
from bingo_grading.sources.constants import ACTION_SOURCE_FAMILIES, source_families

from .._support import requires

ROOT = Path(__file__).resolve().parents[2]
GRAPH = actionsets.default_path("26.3")
SNAPSHOT = ROOT / "data" / "stats" / "26.3"
RECIPE_FACTS = (
    ROOT / "data" / "upstream" / "26.3" / "recipe-analysis" / "facts" / "recipe.jsonl"
)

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


@needs_graph
def test_subject_bearing_sources_exist_in_upstream(graph, ctx: CaseContext) -> None:
    """带 subject 的来源族：subject 必须在对应数据面里存在。

    检查的四个族各自的数据面：

    | 族 | subject 形状 | 数据面 |
    |---|---|---|
    | `recipe` | `minecraft:<item>` | 上游 recipe 事实的产出集 |
    | `mob_spawn` | `minecraft:<mob>`（另见 `SPECIAL_SPAWNS`） | 统计 `mob_spawn.subject` |
    | `loot_expectation` | `minecraft:<subject>` | 统计 `loot_expectation.subject` |
    | `trade_offer` | `<profession>/<level>` | 统计 `trade_offer.subject`（带命名空间） |

    `mob_spawn` 的例外是 `sources/actions/mobs.py::SPECIAL_SPAWNS`（幻翼靠玩家不睡触发，
    不在任何群系/结构刷怪表里）。四族的 subject 在统计里带 `minecraft:` 前缀、在
    `action.source` 里有的带有的不带，所以双方统一剥掉 `minecraft:` 前缀后再比较。
    """
    def bare(name: str) -> str:
        return name.removeprefix("minecraft:")

    pools = {
        "recipe": {bare(name) for name in ctx.recipe_outputs(pack=ctx.pack_version())},
        "mob_spawn": {bare(row.subject) for row in ctx.store.of_type("mob_spawn")}
        | {bare(name) for name in SPECIAL_SPAWNS},
        "loot_expectation": {
            bare(row.subject) for row in ctx.store.of_type("loot_expectation")
        },
        "trade_offer": {
            bare(row.subject) for row in ctx.store.of_type("trade_offer")
        },
    }

    problems: list[str] = []
    for action in graph.actionset.actions:
        for part in action.source.split("+"):
            head, sep, rest = part.partition(":")
            if not sep or not rest or head not in pools:
                continue
            if bare(rest) not in pools[head]:
                problems.append(f"{action.action_id}: source={action.source!r}")
    assert not problems, (
        "来源 subject 在上游数据里找不到：\n" + "\n".join(problems[:20])
    )
