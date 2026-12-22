"""检查套件的 pytest 引导：配置、真实数据夹具。

`tests/` 的夹具保证 hermetic（任何真实数据依赖都在 `checks/`）；这里的夹具
直接读仓库内产物，缺失时**告警并跳过**。
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _bootstrap() -> None:
    """与 `tests/conftest.py` 同源：在第一次访问 `paths` 上游配置前备好 `BG_CONFIG`。"""
    if os.environ.get("BG_CONFIG"):
        return
    local = ROOT / "config.yml"
    if local.exists():
        os.environ["BG_CONFIG"] = str(local)
        return
    values = {
        "recipe_analysis": ROOT / "_no_such_upstream_" / "RecipeAnalysis",
        "collector": ROOT / "_no_such_upstream_" / "WorldGenStatsCollector",
    }
    directory = Path(tempfile.mkdtemp(prefix="bg-check-config-"))
    target = directory / "config.yml"
    lines = ["paths:"] + [
        f"  {key}: {value.as_posix()}" for key, value in values.items()
    ]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ["BG_CONFIG"] = str(target)


_bootstrap()

from ._support import data_available, stats_available  # noqa: E402


@pytest.fixture(scope="session")
def snapshot_26_3():
    """进程内共享只读统计快照；缺失时告警并跳过。"""
    if not stats_available():
        from ._support import requires, STATS

        requires(False, f"缺少统计快照 {STATS}")  # 告警（返回的 mark 不需要）
        pytest.skip(f"缺少统计快照 {STATS}")
    from bingo_grading import paths
    from bingo_grading.stats import store

    return store.load(paths.STATS_ROOT / "26.3")


@pytest.fixture(scope="module")
def ctx(snapshot_26_3):
    """每个检查模块独立持有装配缓存和说明。"""
    from bingo_grading.case.context import CaseContext

    return CaseContext(store=snapshot_26_3)
