"""确定性 × 环境：`PYTHONHASHSEED` 变化不改变动作图与全库评分（§5.3）。

集合迭代顺序随 `PYTHONHASHSEED` 变化；同一份输入三次运行跑出三份哈希时，
问题不会报错，只会表现为「偶尔哈希不同」。这里在三个种子下各起一个子进程，
跑 `bg index actions` 与 `bg grade --all`，比对产物逐字节一致。

用 `slow` 标记：三次重建动作图 + 三次全库评分，约 10 秒。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from .._support import data_available, requires

pytestmark = [
    requires(data_available(), "需要统计快照与来源索引"),
    pytest.mark.slow,
]

SEEDS = ("1", "2", "3")
CLI_BOOT = (
    "import sys; "
    "from bingo_grading.cli import main; "
    "sys.exit(main(sys.argv[1:]))"
)


def _run(argv: list[str], *, seed: str) -> None:
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = seed
    result = subprocess.run(
        [sys.executable, "-c", CLI_BOOT, *argv],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, (
        f"子进程失败（PYTHONHASHSEED={seed}）：{argv}\n"
        f"{result.stdout[-2000:]}\n{result.stderr[-2000:]}"
    )


def test_pythonhashseed_does_not_change_outputs(tmp_path: Path) -> None:
    """三个种子下的动作图与全库评分必须逐字节一致。

    两次子进程调用都用同一个种子：`index actions` 写临时图（不覆盖
    `build/26.3/actions.jsonl`），`grade --all` 读刚写的那张图。
    """
    outputs: dict[str, tuple[bytes, bytes]] = {}
    for seed in SEEDS:
        work = tmp_path / f"seed{seed}"
        work.mkdir()
        actions_path = work / "actions.jsonl"
        grade_path = work / "all.json"
        _run(
            ["index", "actions", "--pack-version", "26.3", "--out", str(actions_path)],
            seed=seed,
        )
        _run(
            [
                "grade",
                "--all",
                "--pack-version",
                "26.3",
                "--actions",
                str(actions_path),
                "--out",
                str(grade_path),
            ],
            seed=seed,
        )
        outputs[seed] = (actions_path.read_bytes(), grade_path.read_bytes())

    actions_ref, grade_ref = outputs[SEEDS[0]]
    for seed in SEEDS[1:]:
        actions_bytes, grade_bytes = outputs[seed]
        assert actions_bytes == actions_ref, (
            f"PYTHONHASHSEED={seed} 的动作图与种子 {SEEDS[0]} 不一致"
        )
        assert grade_bytes == grade_ref, (
            f"PYTHONHASHSEED={seed} 的全库评分与种子 {SEEDS[0]} 不一致"
        )
