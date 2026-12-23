"""数据驱动的路线锚点（TODO §5.6）。

锚点是「必须保持当前路线/量级」的重点物品清单：`checks/self/test_route_anchors.py`
读取 `checks/refs/anchors.json`（场景绑定参考、不入库），`bg audit` 按可计算判据
刷新候选并检查已登记锚点有没有漂移。新增锚点只改 JSON，不改测试代码。

判据只保留能从全库表直接算出来的几条：

- **只有 1 条路线且上游来源主体 ≥ 2**：`emit` 丢来源时，图上只剩一条路，
  但来源索引里明明有跨表 / 跨机制的记录。
- **成本 < 最便宜原料（严格下界）**：配方需要至少 1 个整件原料时，产出
  不可能比原料还便宜；违反说明整条链被免费合并。这是不变量检查，通常为 0。
- **整次/均摊差距 ≥ 阈值**：机制显形候选（一趟的固定成本 vs 单件均摊）。

「族内离群」按名字词元分组（`*_pickaxe` 之类）噪声太大，族本身没有语义，
已决策不做。
"""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from . import paths

SCHEMA = 1
DEFAULT_SPREAD_RATIO = 3.0
DEFAULT_COST_TOLERANCE = 0.25
ANCHOR_KINDS = ("regression", "mechanism", "fixture")


class AnchorError(ValueError):
    """锚点清单格式不可用。"""


def default_path() -> Path:
    """锚点清单的默认位置：`checks/refs/anchors.json`（场景绑定参考，不入库）。"""
    return paths.REFS_ROOT / "anchors.json"


@dataclass(frozen=True)
class Anchor:
    item: str
    kind: str
    why: str
    expect_route: str | None
    expect_whole_cost_tu: float | None = None
    tolerance: float = DEFAULT_COST_TOLERANCE

    @classmethod
    def from_dict(cls, raw: Mapping) -> "Anchor":
        if not isinstance(raw, Mapping):
            raise AnchorError(f"锚点条目必须是对象：{raw!r}")
        item = raw.get("item")
        if not isinstance(item, str) or not item.strip():
            raise AnchorError(f"锚点缺少 item：{raw!r}")
        kind = raw.get("kind")
        if kind not in ANCHOR_KINDS:
            raise AnchorError(
                f"{item} 的 kind 必须是 {'/'.join(ANCHOR_KINDS)} 之一，拿到 {kind!r}"
            )
        why = raw.get("why")
        if not isinstance(why, str) or not why.strip():
            raise AnchorError(f"{item} 缺少 why（登记理由）")
        expect = raw.get("expect")
        if not isinstance(expect, Mapping) or "route" not in expect:
            raise AnchorError(f"{item} 缺少 expect.route（不可行写 null）")
        route = expect.get("route")
        if route is not None and (not isinstance(route, str) or not route.strip()):
            raise AnchorError(f"{item} 的 expect.route 必须是非空字符串或 null")
        whole = expect.get("whole_cost_tu")
        if route is None and whole is not None:
            raise AnchorError(f"{item} 预期不可行，不能同时记 whole_cost_tu")
        if whole is not None:
            if not isinstance(whole, (int, float)) or not math.isfinite(whole) or whole <= 0:
                raise AnchorError(f"{item} 的 whole_cost_tu 必须是正数：{whole!r}")
            whole = float(whole)
        tolerance = expect.get("tolerance", DEFAULT_COST_TOLERANCE)
        if (
            not isinstance(tolerance, (int, float))
            or not math.isfinite(tolerance)
            or tolerance < 0
        ):
            raise AnchorError(f"{item} 的 tolerance 必须是非负数：{tolerance!r}")
        return cls(
            item=item,
            kind=kind,
            why=why.strip(),
            expect_route=route,
            expect_whole_cost_tu=whole,
            tolerance=float(tolerance),
        )


def load_anchors(path: Path | None = None) -> list[Anchor]:
    target = Path(path) if path is not None else default_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise AnchorError(f"锚点清单不存在：{target}") from exc
    except json.JSONDecodeError as exc:
        raise AnchorError(f"锚点清单不是合法 JSON：{target}：{exc}") from exc
    if not isinstance(data, Mapping):
        raise AnchorError(f"锚点清单顶层必须是对象：{target}")
    if data.get("schema") != SCHEMA:
        raise AnchorError(
            f"锚点清单 schema 必须是 {SCHEMA}，拿到 {data.get('schema')!r}"
        )
    entries = data.get("anchors")
    if not isinstance(entries, list):
        raise AnchorError(f"锚点清单缺少 anchors 数组：{target}")
    anchors: list[Anchor] = []
    seen: set[str] = set()
    for raw in entries:
        anchor = Anchor.from_dict(raw)
        if anchor.item in seen:
            raise AnchorError(f"锚点重复：{anchor.item}")
        seen.add(anchor.item)
        anchors.append(anchor)
    return anchors


def scenario_pack(path: Path) -> str | None:
    """锚点清单是给哪个版本登记的；没写返回 `None`。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    scenario = data.get("scenario") if isinstance(data, Mapping) else None
    pack = scenario.get("pack_version") if isinstance(scenario, Mapping) else None
    return pack if isinstance(pack, str) else None


def producers_by_item(actions: Iterable[Mapping]) -> dict[str, list[str]]:
    """每个物品的产出动作 id 列表。"""
    producers: dict[str, list[str]] = {}
    for action in actions:
        action_id = action.get("action_id")
        if not action_id:
            continue
        for name in (action.get("yields") or {}):
            producers.setdefault(name, []).append(action_id)
    return producers


def source_groups(source_rows: Iterable[Mapping]) -> dict[str, list[dict]]:
    """按物品把来源索引行归并成 `(source_type, subject)` 主体列表。

    同一张表的多个 entry（`×8`）合成一条，跨表 / 跨机制才分开——那才是
    「图上只有一条路，但上游明明有多处来源」的信号。
    """
    grouped: dict[str, Counter[tuple[str, str]]] = {}
    for row in source_rows:
        item = row.get("item")
        if not item:
            continue
        key = (str(row.get("source_type", "?")), str(row.get("subject", "?")))
        grouped.setdefault(item, Counter())[key] += 1
    result: dict[str, list[dict]] = {}
    for item, counter in grouped.items():
        entries = [
            {"source_type": source_type, "subject": subject, "records": count}
            for (source_type, subject), count in counter.items()
        ]
        entries.sort(
            key=lambda entry: (
                -entry["records"],
                entry["source_type"],
                entry["subject"],
            )
        )
        result[item] = entries
    return result


def single_route_upstream_multi(
    rows: Sequence[Mapping],
    actions: Iterable[Mapping],
    source_rows: Iterable[Mapping],
) -> tuple[int, list[dict]]:
    """只有 1 条路线、`confidence != high`，且上游来源主体 ≥ 2 的物品。"""
    producers = producers_by_item(actions)
    groups = source_groups(source_rows)
    single_total = 0
    candidates: list[dict] = []
    for row in rows:
        item = row["item"]
        ids = producers.get(item, [])
        if len(ids) != 1 or row.get("confidence") == "high":
            continue
        single_total += 1
        entries = groups.get(item, [])
        if len(entries) < 2:
            continue
        candidates.append(
            {
                "item": item,
                "producers": list(ids),
                "route": row.get("route") or None,
                "whole_cost_tu": row.get("whole_cost_tu"),
                "cost_tu": row.get("cost_tu"),
                "confidence": row.get("confidence"),
                "sources": row.get("sources"),
                "segments": row.get("segments"),
                "uncovered_own": row.get("uncovered_own"),
                "upstream_count": len(entries),
                "upstream_groups": entries,
            }
        )
    candidates.sort(
        key=lambda entry: (
            -entry["upstream_count"],
            -sum(group["records"] for group in entry["upstream_groups"]),
            -(entry.get("uncovered_own") or 0),
            entry["item"],
        )
    )
    return single_total, candidates


def below_cheapest_ingredient(
    rows: Sequence[Mapping], actions_by_id: Mapping[str, Mapping]
) -> dict:
    """整次成本 < 最便宜原料的严格下界检查。

    只比较「拿 1 件产出至少要消耗 ≥ 1 件某 `per_use` 原料」的边：此时
    `whole(产出) >= whole(原料)` 必然成立。按 `qty / yields` 折算后仍 ≥ 1
    才算，避免被 4/6/16 产量的配方淹没。
    """
    by_item = {row["item"]: row for row in rows}
    checked_actions = 0
    checked_edges = 0
    violations: list[dict] = []
    for row in rows:
        item = row["item"]
        whole = row.get("whole_cost_tu")
        action = actions_by_id.get(row.get("route") or "")
        if not whole or whole <= 0 or action is None:
            continue
        yields = float((action.get("yields") or {}).get(item, 0.0))
        if yields <= 0:
            continue
        has_edge = False
        for requirement in action.get("requires") or []:
            if requirement.get("mode") != "per_use":
                continue
            ingredient = by_item.get(requirement.get("item"))
            if ingredient is None or not ingredient.get("whole_cost_tu"):
                continue
            need = float(requirement.get("qty", 0.0)) / yields
            if need < 1.0 - 1e-9:
                continue
            checked_edges += 1
            has_edge = True
            if whole < ingredient["whole_cost_tu"] * 0.999:
                violations.append(
                    {
                        "item": item,
                        "whole_cost_tu": round(whole, 4),
                        "ingredient": requirement["item"],
                        "ingredient_whole_cost_tu": round(
                            ingredient["whole_cost_tu"], 4
                        ),
                        "qty": float(requirement.get("qty", 0.0)),
                        "need": round(need, 4),
                        "yields": yields,
                        "ratio": round(whole / ingredient["whole_cost_tu"], 4),
                        "route": action["action_id"],
                    }
                )
        if has_edge:
            checked_actions += 1
    violations.sort(key=lambda entry: (entry["ratio"], entry["item"], entry["ingredient"]))
    return {
        "checked_actions": checked_actions,
        "checked_edges": checked_edges,
        "violations": violations,
    }


def whole_amortised_spread(
    rows: Sequence[Mapping], threshold: float = DEFAULT_SPREAD_RATIO
) -> dict:
    """整次成本 / 均摊单价的倍数排序；倍数 ≥ 阈值进入候选。"""
    items: list[dict] = []
    inversions = 0
    measured = 0
    for row in rows:
        whole, amort = row.get("whole_cost_tu"), row.get("cost_tu")
        if whole is None or amort is None or amort <= 0:
            continue
        measured += 1
        ratio = whole / amort
        if ratio < 1:
            inversions += 1
        if ratio >= threshold:
            items.append(
                {
                    "item": row["item"],
                    "ratio": ratio,
                    "whole_cost_tu": whole,
                    "cost_tu": amort,
                    "segments": row.get("segments"),
                    "confidence": row.get("confidence"),
                    "route": row.get("route") or None,
                }
            )
    items.sort(key=lambda entry: (-entry["ratio"], entry["item"]))
    for entry in items:
        entry["ratio"] = round(entry["ratio"], 4)
        entry["whole_cost_tu"] = round(entry["whole_cost_tu"], 4)
        entry["cost_tu"] = round(entry["cost_tu"], 4)
    return {
        "threshold": threshold,
        "measured": measured,
        "count": len(items),
        "whole_below_cost": inversions,
        "items": items,
    }


def anchor_drift(
    anchors: Sequence[Anchor], rows: Sequence[Mapping]
) -> list[dict]:
    """已登记锚点的预期与全库表是否一致。"""
    by_item = {row["item"]: row for row in rows}
    drift: list[dict] = []
    for anchor in anchors:
        row = by_item.get(anchor.item)
        if row is None:
            drift.append({"item": anchor.item, "reason": "missing_from_grade"})
            continue
        actual_route = row.get("route") or None
        if actual_route != anchor.expect_route:
            drift.append(
                {
                    "item": anchor.item,
                    "reason": "route",
                    "expected": anchor.expect_route,
                    "actual": actual_route,
                }
            )
            continue
        expected_cost = anchor.expect_whole_cost_tu
        if expected_cost is None:
            continue
        actual_cost = row.get("whole_cost_tu")
        if (
            actual_cost is None
            or abs(actual_cost - expected_cost) > anchor.tolerance * expected_cost
        ):
            drift.append(
                {
                    "item": anchor.item,
                    "reason": "whole_cost_tu",
                    "expected": expected_cost,
                    "actual": actual_cost,
                    "tolerance": anchor.tolerance,
                }
            )
    return drift


def build_report(
    rows: Sequence[Mapping],
    actions: Sequence[Mapping],
    source_rows: Sequence[Mapping],
    *,
    anchors: Sequence[Anchor] = (),
    spread_ratio: float = DEFAULT_SPREAD_RATIO,
    inputs: Mapping[str, str] | None = None,
    anchor_path: str | None = None,
) -> dict:
    """把三类判据与锚点漂移汇总成一份可落盘的报告。"""
    actions_by_id = {
        action["action_id"]: action
        for action in actions
        if action.get("action_id")
    }
    single_total, single_items = single_route_upstream_multi(
        rows, actions, source_rows
    )
    cost_check = below_cheapest_ingredient(rows, actions_by_id)
    spread = whole_amortised_spread(rows, spread_ratio)

    merged: dict[str, dict] = {}
    by_item = {row["item"]: row for row in rows}

    def note(item: str, criterion: str, detail: str) -> None:
        entry = merged.setdefault(item, {"item": item, "reasons": []})
        entry["reasons"].append({"criterion": criterion, "detail": detail})

    for entry in single_items:
        note(
            entry["item"],
            "single_route_upstream_multi",
            f"producers=1, upstream_groups={entry['upstream_count']}, "
            f"confidence={entry['confidence']}",
        )
    for entry in spread["items"]:
        note(
            entry["item"],
            "whole_vs_amortised",
            f"ratio={entry['ratio']}x, threshold={spread_ratio}x",
        )
    for entry in cost_check["violations"]:
        note(entry["item"], "cost_below_ingredient", f"ratio={entry['ratio']}")

    anchor_items = {anchor.item for anchor in anchors}
    for item, entry in merged.items():
        row = by_item.get(item, {})
        entry.update(
            {
                "route": row.get("route") or None,
                "whole_cost_tu": row.get("whole_cost_tu"),
                "cost_tu": row.get("cost_tu"),
                "confidence": row.get("confidence"),
                "sources": row.get("sources"),
                "segments": row.get("segments"),
                "uncovered_own": row.get("uncovered_own"),
                "anchor": item in anchor_items,
            }
        )
    candidates = sorted(merged.values(), key=lambda entry: entry["item"])
    drift = anchor_drift(anchors, rows)
    return {
        "schema": SCHEMA,
        "inputs": dict(inputs or {}),
        "anchors_path": anchor_path,
        "anchors": {
            "count": len(anchors),
            "drift": drift,
        },
        "criteria": {
            "single_route_upstream_multi": {
                "single_route_total": single_total,
                "count": len(single_items),
                "items": single_items,
            },
            "below_cheapest_ingredient": cost_check,
            "whole_vs_amortised": spread,
        },
        "candidates": candidates,
        "summary": {
            "single_route_total": single_total,
            "single_route_upstream_multi": len(single_items),
            "below_ingredient_violations": len(cost_check["violations"]),
            "whole_vs_amortised": spread["count"],
            "candidates": len(candidates),
            "anchors": len(anchors),
            "anchor_drift": len(drift),
        },
    }


def _short_subject(subject: str) -> str:
    return subject.split("/")[-1]


def render_markdown(report: Mapping) -> str:
    """候选报告的 Markdown 版（给人筛选）。"""
    criteria = report["criteria"]
    single = criteria["single_route_upstream_multi"]
    below = criteria["below_cheapest_ingredient"]
    spread = criteria["whole_vs_amortised"]
    summary = report["summary"]
    lines = [
        "# 路线锚点候选审计",
        "",
        "由 `bg audit` 生成。判据只保留可计算项；**族内离群判据已弃用**",
        "（按名字词元分族没有语义，噪声大于信号）。",
        "",
        "## 输入",
        "",
    ]
    for key, value in sorted((report.get("inputs") or {}).items()):
        lines.append(f"- `{key}`: `{value}`")
    lines += [
        "",
        "## 判据规模",
        "",
        "| 判据 | 结果 |",
        "|---|---:|",
        f"| 只有 1 条路线且 confidence != high | {single['single_route_total']} |",
        f"| 　其中上游来源主体 ≥ 2 | {single['count']} |",
        f"| 成本 < 最便宜原料（严格下界） | {len(below['violations'])} 条违规 "
        f"（检查 {below['checked_edges']} 条边 / {below['checked_actions']} 条动作） |",
        f"| 整次/均摊 ≥ {spread['threshold']}× | {spread['count']} "
        f"（共 {spread['measured']} 件可算） |",
        f"| 合并候选 | {summary['candidates']} |",
        f"| 已登记锚点 | {summary['anchors']}（漂移 {summary['anchor_drift']}） |",
        "",
        f"## 只有 1 条路线且上游来源主体 ≥ 2（{single['count']}）",
        "",
        "上游来源 = `source_index.jsonl` 按 `(source_type, subject)` 归并；",
        "`×n` 是同一主体的记录数。跨主体才是疑似丢来源的看点。",
        "",
        "| 物品 | 路线 | 整次 TU | conf | 上游主体 | 来源构成 |",
        "|---|---|---:|---|---:|---|",
    ]
    for entry in single["items"]:
        parts = [
            f"{group['source_type']}/{_short_subject(group['subject'])}×{group['records']}"
            for group in entry["upstream_groups"]
        ]
        route = entry.get("route") or "（无可行路线）"
        whole = entry.get("whole_cost_tu")
        whole_text = "" if whole is None else f"{whole:.2f}"
        lines.append(
            f"| `{entry['item']}` | `{route}` | {whole_text} | "
            f"{entry.get('confidence')} | {entry['upstream_count']} | "
            f"{'<br>'.join(parts)} |"
        )
    lines += [
        "",
        f"## 整次/均摊 ≥ {spread['threshold']}×（{spread['count']}）",
        "",
        f"整次 < 均摊的反常行：{spread['whole_below_cost']} 件（曲线与整次求解器口径差异）。",
        "",
        "| 物品 | 整次/均摊 | 整次 TU | 均摊 TU | 段数 | conf | 路线 |",
        "|---|---:|---:|---:|---:|---|---|",
    ]
    for entry in spread["items"]:
        lines.append(
            f"| `{entry['item']}` | {entry['ratio']:.2f}× | "
            f"{entry['whole_cost_tu']:.2f} | {entry['cost_tu']:.2f} | "
            f"{entry.get('segments')} | {entry.get('confidence')} | "
            f"`{entry.get('route') or '（无）'}` |"
        )
    lines += [
        "",
        "## 成本 < 最便宜原料（严格下界）",
        "",
        "按 `qty / yields >= 1` 折算后比较整次成本（均摊曲线与整次口径不可混比）。",
        "",
    ]
    if below["violations"]:
        lines += [
            "| 物品 | 整次 TU | 原料 | 原料整次 TU | need | 倍数 | 路线 |",
            "|---|---:|---|---:|---:|---:|---|",
        ]
        for entry in below["violations"]:
            lines.append(
                f"| `{entry['item']}` | {entry['whole_cost_tu']:.2f} | "
                f"`{entry['ingredient']}` | "
                f"{entry['ingredient_whole_cost_tu']:.2f} | "
                f"{entry['need']:.3f} | {entry['ratio']:.3f}× | "
                f"`{entry['route']}` |"
            )
    else:
        lines.append(
            f"当前无违规（检查 {below['checked_edges']} 条严格边、"
            f"{below['checked_actions']} 条动作）。"
        )
    lines += [
        "",
        f"## 合并候选（{summary['candidates']}）",
        "",
        "| 物品 | 命中判据 | 路线 | 整次 TU | 已登记 |",
        "|---|---|---|---:|---|",
    ]
    for entry in report["candidates"]:
        reasons = "；".join(
            f"{reason['criterion']}（{reason['detail']}）"
            for reason in entry["reasons"]
        )
        whole = entry.get("whole_cost_tu")
        whole_text = "" if whole is None else f"{whole:.2f}"
        lines.append(
            f"| `{entry['item']}` | {reasons} | "
            f"`{entry.get('route') or '（无）'}` | {whole_text} | "
            f"{'✓' if entry.get('anchor') else ''} |"
        )
    drift = report["anchors"]["drift"]
    lines += [
        "",
        f"## 已登记锚点漂移（{len(drift)}）",
        "",
    ]
    if drift:
        lines += [
            "| 物品 | 原因 | 预期 | 实际 |",
            "|---|---|---|---|",
        ]
        for entry in drift:
            lines.append(
                f"| `{entry['item']}` | {entry['reason']} | "
                f"`{entry.get('expected')}` | `{entry.get('actual')}` |"
            )
    else:
        lines.append("无漂移。")
    lines.append("")
    return "\n".join(lines)
