"""检查套件的公共路径与「跳过 + 告警」辅助。

与 `tests/` 的区别：检查不是 hermetic 的，依赖上游产物、前序产物或仓库外的
参考文件。缺前提时**跳过并告警**，绝不静默通过。
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACK = "26.3"
STATS = ROOT / "data" / "stats" / PACK
UPSTREAM = ROOT / "data" / "upstream" / PACK
INDEX = ROOT / "build" / PACK / "source_index.jsonl"
GRAPH = ROOT / "build" / PACK / "actions.jsonl"
REFS = ROOT / "checks" / "refs"
ANCHORS = REFS / "anchors.json"
GRADE_BASELINE = REFS / f"grade_baseline_{PACK}.csv"
GRADE_BASELINE_META = REFS / f"grade_baseline_{PACK}.meta.json"


def stats_available() -> bool:
    """统计快照是否存在（`spatial.jsonl.gz` 或未压缩版 + `facts.jsonl`）。"""
    if not (STATS / "facts.jsonl").exists():
        return False
    return (STATS / "spatial.jsonl.gz").exists() or (STATS / "spatial.jsonl").exists()


def graph_available() -> bool:
    return GRAPH.exists()


def data_available() -> bool:
    return stats_available() and INDEX.exists()


def requires(available: bool, reason: str):
    """缺少前提时：告警 + 跳过。

    返回 `pytest.mark.skipif` 标记（可作装饰器或赋给模块级 `pytestmark`）。
    先 `warnings.warn` 再跳过——只 skip 不告警会让人以为检查通过了。
    """
    if not available:
        warnings.warn(f"跳过检查（依赖缺失）：{reason}", UserWarning, stacklevel=2)
    return pytest.mark.skipif(not available, reason=reason)


def require_sample(available: bool, reason: str) -> None:
    """检查跑到一半才知道的前提（采样里有没有扫到某个房间）：没有就告警 + 跳过。"""
    if not available:
        warnings.warn(f"跳过检查（采样不足）：{reason}", UserWarning, stacklevel=2)
        pytest.skip(reason)


def input_digest() -> str:
    """当前场景的输入指纹（`actionsets.digest_inputs` 同一口径）。

    参考文件必须携带同一指纹：不一致 = 参考与本次运行场景不同，要显式刷新。
    """
    from bingo_grading import paths
    from bingo_grading.sources import actionsets
    from bingo_grading.sources.actions.common import default_index

    return actionsets.digest_inputs(
        pack=PACK,
        index_path=default_index(PACK),
        stats_path=paths.STATS_ROOT / PACK,
    )
