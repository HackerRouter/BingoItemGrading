"""路线锚点清单与审计判据（纯逻辑 + JSON 契约）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bingo_grading import anchors
from bingo_grading.anchors import Anchor, AnchorError

from .._support import ANCHORS, requires


@requires(ANCHORS.exists(), f"缺锚点参考 {ANCHORS}（先显式刷新）")
def test_repository_anchors_load() -> None:
    """锚点参考必须合法，且覆盖测试里已有的路线主体。"""
    loaded = anchors.load_anchors(ANCHORS)
    assert loaded, "锚点清单不能为空"
    assert all(anchor.item.startswith("minecraft:") for anchor in loaded)
    assert all(anchor.why.strip() for anchor in loaded)
    # 现有语义测试里的路线主体已经迁移进来，新增锚点不再改测试代码。
    assert len(loaded) >= 46
