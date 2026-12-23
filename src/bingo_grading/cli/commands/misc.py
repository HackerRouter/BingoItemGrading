"""自检与单点查询：`doctor` / `config` / `stat` / `audit`。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ... import anchors as anchors_module
from ... import config as config_module
from ... import paths, structure_placement
from ...sources import actionsets
from ...sources import graph as graph_module
from ...sources import index as source_index
from ...sources.actions import default_index
from ...sources.knowledge import KnowledgeError, load_routes, load_structure_maps_for, probabilities_table
from ...sources.structure_audit import audit as audit_structures
from ...stats import store as stats_store
from ...stats.model import StatError
from ...stats.resolver import StatQuery, StatResolver
from ...plan.actions import ACTION_KINDS

from ..common import graph_path, print_json, stats_path




def cmd_kinds(args: argparse.Namespace) -> int:
    """动作前缀的计数口径清单：离散（按整次）还是可分割（按件摊）。

    `--out` 写成 Markdown 供文档引用；直接跑则打到终端。表在
    `plan/actions.py::ACTION_KINDS`，`ATOMIC_PREFIXES` 由它派生——
    这份清单不会与求解器口径漂移。
    """
    rows = list(ACTION_KINDS)
    discrete = sum(1 for kind in rows if kind.discrete)
    if args.out:
        lines = [
            "# 动作前缀的计数口径",
            "",
            "> 由 `bg kinds --out docs/data/action-kinds.md` 生成，不要手改。",
            "",
            "`discrete` 决定「凑 N 件」怎么计次：**离散**按 `ceil(N / 单次产出)`；",
            "**可分割**按 `N / 单次产出`。单次产出恰为 1 时两者同值，语义仍要分清。",
            "",
            f"共 {len(rows)} 个前缀：离散 {discrete} 个，可分割 {len(rows) - discrete} 个。",
            "",
            "| 前缀 | 计数口径 | 理由 |",
            "|---|---|---|",
        ]
        for kind in rows:
            flag = "离散" if kind.discrete else "可分割"
            lines.append(f"| `{kind.prefix}:` | {flag} | {kind.why} |")
        lines.append("")
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text("\n".join(lines), encoding="utf-8", newline="\n")
        print(f"写入 {args.out}（{len(rows)} 条）")
        return 0

    width = max(len(kind.prefix) for kind in rows) + 1
    for kind in rows:
        flag = "离散  " if kind.discrete else "可分割"
        print(f"{kind.prefix + ':':<{width}} {flag}  {kind.why}")
    print()
    print(f"共 {len(rows)} 个前缀：离散 {discrete}，可分割 {len(rows) - discrete}")
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    """显示固定的项目目录与配置给出的上游目录。配置缺失时由 `main` 报错退出。"""
    file = config_module.find_config()

    def describe(values: dict) -> dict:
        return {
            key: {"path": str(value), "exists": value.exists()}
            for key, value in values.items()
        }

    payload = {
        "config_file": None if file is None else str(file),
        "config_template": str(paths.ROOT / "config.example.yml"),
        "fixed": describe(paths.FIXED_ROOTS),
        "configured": describe(paths.roots()),
        "resolution": paths.summary(args.pack),
    }
    print_json(payload)
    return 0


def _unseen_sets(store, pack: str) -> frozenset[str]:
    """数据包定义了、这次采样却没有密度行的结构集合。

    与「改名 / 上游不再测量」不同：名字还在数据包里，只是一处也没扫到。整份快照都没有
    密度行时说明没扫结构，不归到这里。
    """
    measured = {row.subject for row in store.of_type("structure_density")}
    if not measured:
        return frozenset()
    defined = {entry["id"] for entry in structure_placement.structure_sets(pack)}
    return frozenset(defined - measured)


def _pack_paths(pack: str) -> tuple[str, ...] | None:
    """这个版本的战利品表与结构模板路径（去掉命名空间与后缀）；没有数据包时返回 `None`。"""
    roots = [paths.loot_tables(pack), paths.structure_templates(pack)]
    if not any(root.exists for root in roots):
        return None
    return tuple(
        file.relative_to(root.path).with_suffix("").as_posix()
        for root in roots
        if root.exists
        for file in root.path.rglob("*.*")
    )


def _stale_structure_import(rows) -> bool:
    """快照是不是旧导入器生成的：按实例合成过容器的模板行，没有一条带起点数。

    个别结构对不上实测时本来就不并入起点数，所以要「一条都没有」才算。
    """
    composed = [row for row in rows if row.value.get("loot_tables_per_start")]
    return bool(composed) and not any("starts" in row.value for row in composed)


def cmd_doctor(args: argparse.Namespace) -> int:
    args.label = args.label or args.pack
    checks: list[tuple[str, bool, str]] = []

    path = graph_path(args.label, args.graph)
    try:
        graph = graph_module.load(path)
        checks.append(("upstream", True, f"{len(graph.rules)} 条规则，{graph.label}"))
    except graph_module.GraphError as exc:
        checks.append(("upstream", False, str(exc)))

    snapshot = stats_path(args.pack, args.stats)
    # 结构集合对账要用到 store；读失败时留 None，后面的检查自己跳过。
    store = None
    try:
        store = stats_store.load(snapshot)
        packs = ", ".join(sorted(store.pack_versions()))
        checks.append(("stats", True, f"{len(store.rows)} 行，pack={packs}"))
        parents = store.check_parents()
        if parents:
            checks.append(("stats-parents", False, f"{len(parents)} 条 parent_scope 悬空"))
        else:
            checks.append(("stats-parents", True, "回退链完整"))
        # 采集侧读不到结构集合表时会把集合名换成结构 id，schema 不变。
        # 那种行在这里可见；不拦的话集合级查询会全部落空、行程成本静默归零。
        # `source=feature`（沙漠水井）不在结构集合表里，`setKnown` 恒为 false，
        # 是设计如此，不算失配。
        unknown = [
            row.subject
            for row in store.of_type("structure_density")
            if row.value.get("set_known") is False
            and row.value.get("source") != "feature"
        ]
        if unknown:
            sample = "、".join(sorted(unknown)[:5])
            checks.append(
                (
                    "stats-sets",
                    False,
                    f"{len(unknown)} 个结构集合未被采集侧识别（subject 实为结构 id）：{sample}",
                )
            )
        else:
            checks.append(("stats-sets", True, "结构集合标识均由采集侧确认"))
        if _stale_structure_import(store.of_type("structure_content")):
            checks.append(
                (
                    "stats-import",
                    False,
                    "结构行由旧导入器生成（缺 `starts` 与不祥宝库的表），沉重核心等会算不出："
                    "重跑 `bg data ingest`、`bg data loot`",
                )
            )
    except StatError as exc:
        checks.append(("stats", False, str(exc)))

    try:
        probabilities = probabilities_table()
        checks.append(("probabilities", True, f"{len(probabilities)} 条"))
    except KnowledgeError as exc:
        checks.append(("probabilities", False, str(exc)))

    try:
        routes = load_routes(Path(args.knowledge) / "routes.toml")
        checks.append(
            (
                "routes",
                True,
                f"{len(routes.underground_blocks)} 个地下方块，"
                f"{len(routes.underground_block_prefixes)} 个前缀，"
                f"{len(routes.underground_structure_prefixes)} 个地下结构前缀，"
                f"{len(routes.dimension_keywords)} 个维度",
            )
        )
    except KnowledgeError as exc:
        checks.append(("routes", False, str(exc)))

    # 数据来源：运行态只读 data/，缺失即 MISSING，没有上游回退。
    resolved = paths.summary(args.pack)
    layer_note = "；".join(
        f"{name}={item['layer']}" for name, item in resolved["sources"].items()
    )
    checks.append(
        (
            "data-sources",
            resolved["fully_local"],
            ("全部自持 data/" if resolved["fully_local"] else "缺本地快照，先跑 `bg data sync`")
            + f"（{layer_note}）",
        )
    )

    # 图里有物品节点、却没有产出来源行：纯配方物品是正常的（`recipes` 不算来源），
    # 其余说明规则在建索引时被过滤掉了，只有这里能看到——`summary()` 的
    # `unmapped_family` 为空并不代表覆盖完整，recipes 族从不计入它。
    try:
        index_header, _ = source_index.read(default_index(args.pack))
    except FileNotFoundError:
        checks.append(("sources", True, "尚未构建（先跑 `bg index sources`）"))
    except ValueError as exc:
        checks.append(("sources", False, str(exc)))
    else:
        filtered = int(index_header.get("filtered_items") or 0)
        if filtered:
            sample = "、".join(index_header.get("filtered_samples") or ())
            checks.append(("sources", False, f"{filtered} 个物品在图里却没有来源行：{sample}"))
        else:
            checks.append(
                (
                    "sources",
                    True,
                    f"{index_header.get('graph_items', '?')} 个图节点 → "
                    f"{index_header.get('item_count', '?')} 个有来源，"
                    f"{index_header.get('craft_only_items', 0)} 个只有配方",
                )
            )

    try:
        structures = load_structure_maps_for(args.pack)
    except KnowledgeError as exc:
        checks.append(("structures", False, str(exc)))
    else:
        sets = {set_id for _, set_id in structures.loot_prefixes}
        checks.append(
            ("structures", True, f"{len(structures.loot_prefixes)} 条前缀 → {len(sets)} 个结构集合")
        )
        # 升级后上游多测到一个结构集合时，数据会自动进 `data/stats/`，但
        # `[loot_prefixes]` / `[structure_members]` 仍要人工补，漏了只静默降级
        # （整条来源缺席、跑一趟路线消失）。这里把降级变成可枚举的差集。
        if store is not None:
            derivable = frozenset(
                set_id
                for set_id, variants in structures.members
                if any(structure_placement.rarity_chance(args.pack, name) for name in variants)
            )
            unseen = _unseen_sets(store, args.pack) - derivable
            if unseen:
                checks.append(
                    (
                        "structure-unseen",
                        True,
                        f"{len(unseen)} 个集合数据包里有、采样里一处没碰到（很稀有或生成不了，"
                        f"依赖它的路线缺席）：{'、'.join(sorted(unseen))}",
                    )
                )
            report = audit_structures(
                store,
                structures,
                derivable=derivable | unseen,
                pack_paths=_pack_paths(args.pack),
            )
            if report.clean:
                checks.append(
                    ("structure-sets", True, f"{len(structures.members)} 个集合与统计一一对应")
                )
            else:
                checks.append(("structure-sets", False, "；".join(report.problems())))

    # 动作图的前置完整性：前置指向一个不存在的物品时，分层会把它判成 `no_rule`
    # 并静默丢弃——那类 bug（工具名拼错、上游新增需求未接）只能在构建时记账。
    # 必须带上 `expect_digest`：只查 schema 的话，构建策略或输入变了、图却没重建
    # 时这里会照报 OK，实际用的是过期图。
    try:
        actions_file = actionsets.read(
            actionsets.default_path(args.pack),
            expect_digest=actionsets.digest_inputs(
                pack=args.pack,
                index_path=default_index(args.pack),
                stats_path=stats_path(args.pack, args.stats),
            ),
        )
    except actionsets.ActionsFileMissing:
        checks.append(("actions", True, "尚未构建（先跑 `bg index actions`）"))
    except actionsets.ActionsFileError as exc:
        checks.append(("actions", False, str(exc)))
    else:
        missing = actions_file.missing_prereqs
        total = sum(missing.values())
        if total:
            sample = "、".join(f"{name}×{count}" for name, count in list(missing.items())[:5])
            affected = sum(
                any(req.item in missing for req in action.requires)
                for action in actions_file.actionset.actions
            )
            checks.append(
                (
                    "actions",
                    False,
                    f"{affected} 个动作缺前置（{len(missing)} 种物品、{total} 处引用）：{sample}",
                )
            )
        else:
            checks.append(
                ("actions", True, f"{len(actions_file.actionset.actions)} 个动作，前置完整")
            )

    failures = [item for item in checks if not item[1]]
    for name, ok, detail in checks:
        if ok:
            print(f"OK   {name:<18}{detail}")
        else:
            print(f"FAIL {name:<18}{detail}")
    print(f"问题数：{len(failures)}")
    return 1 if failures else 0



def cmd_stats_resolve(args: argparse.Namespace) -> int:
    store = stats_store.load(stats_path(args.pack, args.stats))
    resolver = StatResolver(store)
    query = StatQuery(
        pack_version=args.pack,
        stat_type=args.stat,
        dimension=args.dimension or "",
        biome=args.biome or "",
        subject=args.subject or "",
        condition=args.condition or "",
    )
    try:
        resolved = resolver.resolve(query)
    except StatError as exc:
        print_json({"error": str(exc)})
        return 1
    print_json(resolved.as_dict())
    return 0


def _default_grade_path() -> Path | None:
    files = sorted(
        paths.BUILD_ROOT.glob("all_*.json"),
        key=lambda path: path.stat().st_mtime,
    )
    return files[-1] if files else None


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(paths.ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def cmd_audit(args: argparse.Namespace) -> int:
    """按可计算判据审计路线锚点候选，并检查已登记锚点有没有漂移。

    读全库难度表（`bg grade --all --out ...`）、落盘动作图与来源索引；
    不改任何模型输入。`--out` / `--md` 写候选报告，`--anchors` 覆盖锚点清单。
    """
    grade_path = Path(args.grade) if args.grade else _default_grade_path()
    if grade_path is None or not grade_path.exists():
        print_json(
            {
                "error": (
                    "找不到全库难度表；先跑 `bg grade --all --out build/all_<date>.json`，"
                    "或用 --grade 指定"
                )
            }
        )
        return 1
    actions_path = (
        Path(args.actions)
        if args.actions
        else actionsets.default_path(args.pack_version)
    )
    if not actions_path.exists():
        print_json({"error": f"找不到动作图：{actions_path}（先跑 `bg index actions`）"})
        return 1
    index_path = (
        Path(args.index) if args.index else default_index(args.pack_version)
    )
    if not index_path.exists():
        print_json({"error": f"找不到来源索引：{index_path}（先跑 `bg index sources`）"})
        return 1
    try:
        grade_data = json.loads(grade_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print_json({"error": f"读难度表失败：{grade_path}：{exc}"})
        return 1
    rows = grade_data.get("items") if isinstance(grade_data, dict) else None
    if not isinstance(rows, list):
        print_json({"error": f"难度表缺少 items：{grade_path}"})
        return 1
    actions = []
    try:
        for line in actions_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if isinstance(row, dict) and "action_id" in row:
                actions.append(row)
    except (OSError, json.JSONDecodeError) as exc:
        print_json({"error": f"读动作图失败：{actions_path}：{exc}"})
        return 1
    _, records = source_index.read(index_path)
    source_rows = [record.as_dict() for record in records]
    anchor_file = (
        Path(args.anchors) if args.anchors else anchors_module.default_path()
    )
    try:
        anchors = (
            # 别的版本的锚点拿来比只会得到假漂移。
            anchors_module.load_anchors(anchor_file)
            if anchor_file.exists()
            and anchors_module.scenario_pack(anchor_file) in (None, args.pack_version)
            else []
        )
    except anchors_module.AnchorError as exc:
        print_json({"error": str(exc)})
        return 1
    report = anchors_module.build_report(
        rows,
        actions,
        source_rows,
        anchors=anchors,
        spread_ratio=args.spread_ratio,
        inputs={
            "pack": args.pack_version,
            "grade": _display_path(grade_path),
            "actions": _display_path(actions_path),
            "index": _display_path(index_path),
        },
        anchor_path=_display_path(anchor_file),
    )
    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    if args.md:
        target = Path(args.md)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            anchors_module.render_markdown(report),
            encoding="utf-8",
            newline="\n",
        )
    summary = dict(report["summary"])
    if args.out:
        summary["out"] = _display_path(Path(args.out))
    if args.md:
        summary["md"] = _display_path(Path(args.md))
    print_json(summary)
    return 0
