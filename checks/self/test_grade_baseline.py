"""全库评分基线自检（§5.2）。

把 `bg grade --all --pack-version 26.3` 的当前结果与 `checks/refs/` 下的
`grade_baseline_26.3.csv` 比对六列：
`score` / `tier` / `band` / `cost_tu` / `whole_cost_tu` / `route`。

**这不是正确性证明，只是回归锁**：基线由当前实现的计算结果快照而来，拿它
断言当前结果本身就是同义反复。它的价值是让任何数值/路线漂移都必须显式刷新
参考文件才被接受；参考属于场景绑定产物，放在 `checks/refs/`（不入库）而不是
`tests/` 或 `data/knowledge/`。

参考文件带场景指纹（`grade_baseline_26.3.meta.json` 的 `inputs_digest`）：
指纹不一致说明参考过期，先刷新再跑。刷新是显式命令（位置参数 = 全库评分 JSON）：

    .\\.venv\\Scripts\\python.exe -m checks.self.test_grade_baseline build/all_<日期>.json

跑法：`pytest checks/self/test_grade_baseline.py`（重建动作图 + 全库评分约 6 秒）。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from bingo_grading import cli

from .._support import (
    GRADE_BASELINE,
    GRADE_BASELINE_META,
    data_available,
    input_digest,
    requires,
)

COLUMNS = ("score", "tier", "band", "cost_tu", "whole_cost_tu", "route")


def _load_baseline() -> dict[str, dict[str, str]]:
    with GRADE_BASELINE.open(encoding="utf-8", newline="") as handle:
        return {row["item"]: row for row in csv.DictReader(handle)}


def _cell(value: object) -> str:
    """统一成本表与基线 CSV 的单元格文本：`None` → 空串，浮点 → 4 位小数。"""
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def write_baseline(payload_path: Path, target: Path = GRADE_BASELINE) -> int:
    """从 `bg grade --all --out <json>` 的产物刷新基线 CSV 与场景指纹。

    刷新与比对共用 `COLUMNS` / `_cell`，避免两边口径漂移。指纹写进旁边的
    `.meta.json`（同 stem，后缀 `.meta.json`）。
    """
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    rows = sorted(payload["items"], key=lambda row: row["item"])
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("item", *COLUMNS))
        for row in rows:
            writer.writerow([row["item"], *(_cell(row.get(column)) for column in COLUMNS)])
    meta = {
        "pack_version": payload.get("pack", "26.3"),
        "inputs_digest": input_digest(),
        "columns": ["item", *COLUMNS],
        "source": payload_path.name,
    }
    meta_path = target.with_name(f"{target.stem}.meta.json")
    meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return len(rows)


@requires(GRADE_BASELINE.exists() or GRADE_BASELINE_META.exists(), "缺少全库评分基线参考")
def test_baseline_reference_exists_and_well_formed() -> None:
    """参考 CSV 的表头与唯一性；它是本文件唯一的对照物，不能悄悄变成坏文件。

    两个文件都没有 = 这台机器还没建过基线（不入库），按套件约定跳过并告警；
    只有一个 = 参考残缺，要报错。
    """
    assert GRADE_BASELINE.exists(), f"缺基线参考：{GRADE_BASELINE}"
    assert GRADE_BASELINE_META.exists(), f"缺基线参考指纹：{GRADE_BASELINE_META}"
    with GRADE_BASELINE.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert tuple(reader.fieldnames or ()) == ("item", *COLUMNS)
        rows = list(reader)
    assert len(rows) > 1000, f"基线行数只有 {len(rows)}"
    items = [row["item"] for row in rows]
    assert len(items) == len(set(items)), "基线里有重复物品"
    assert all(item.startswith("minecraft:") for item in items)


@requires(GRADE_BASELINE.exists() and GRADE_BASELINE_META.exists(), "缺少全库评分基线参考")
def test_baseline_reference_matches_scenario() -> None:
    """参考必须与本次运行场景相同（`inputs_digest` 一致）。"""
    meta = json.loads(GRADE_BASELINE_META.read_text(encoding="utf-8"))
    assert meta.get("pack_version") == "26.3", meta.get("pack_version")
    recorded = meta.get("inputs_digest")
    assert recorded, "基线参考缺少 inputs_digest"
    actual = input_digest()
    assert recorded == actual, (
        "基线参考与当前场景不同（输入指纹变了），先刷新：\n"
        "  bg grade --all --pack-version 26.3 --out build/all_<日期>.json\n"
        "  python -m checks.self.test_grade_baseline build/all_<日期>.json\n"
        f"参考={recorded}\n现在={actual}"
    )


@requires(
    data_available() and GRADE_BASELINE.exists() and GRADE_BASELINE_META.exists(),
    "需要统计快照、来源索引与全库评分基线参考",
)
def test_grade_all_matches_baseline(tmp_path: Path, capsys) -> None:
    """重建动作图并跑全库评分，与基线逐件比对六列。

    用 `--actions` 把重建的动作图写到临时目录，不覆盖 `build/26.3/actions.jsonl`
    （那份图由日常 `bg index actions` 维护）。这条用例同时验证：
    同一批输入下重建的动作图与上次评分结果逐位一致。
    """
    actions_path = tmp_path / "actions.jsonl"
    out_path = tmp_path / "all.json"
    rc = cli.main(
        [
            "grade",
            "--all",
            "--pack-version",
            "26.3",
            "--rebuild",
            "--actions",
            str(actions_path),
            "--out",
            str(out_path),
        ]
    )
    capsys.readouterr()  # 进度条与摘要走终端，不污染输出
    assert rc == 0, "bg grade --all --rebuild 失败"
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    actual = {row["item"]: row for row in payload["items"]}
    expected = _load_baseline()

    problems: list[str] = []
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    if missing:
        problems.append(f"基线里有、结果里没有：{missing[:10]}")
    if extra:
        problems.append(f"结果里有、基线里没有：{extra[:10]}")
    for item in sorted(set(expected) & set(actual)):
        for column in COLUMNS:
            want = expected[item][column]
            got = _cell(actual[item].get(column))
            if want != got:
                problems.append(f"{item}: {column} 基线={want!r} 现在={got!r}")
    assert not problems, (
        "全库评分与基线不一致（确认是有意改动后刷新 "
        "`checks/refs/` 参考）：\n" + "\n".join(problems[:30])
    )


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m checks.self.test_grade_baseline <all.json>")
    count = write_baseline(Path(sys.argv[1]))
    print(f"rows={count} target={GRADE_BASELINE} meta={GRADE_BASELINE_META}")
