"""结构刷怪笼白名单与试炼刷怪笼参数。

采集侧按结构包围盒扫到附近地牢/矿道的刷怪笼，`ruined_portal`、村庄、
`trial_chambers` 的 `mob_spawner` 等是误采；这里只保留原版确实会生成
的刷怪笼键，并读取试炼刷怪笼每轮的 `total_mobs`。
"""

from __future__ import annotations

import json
from pathlib import Path

from bingo_grading import paths, structure_spawners


def test_ruined_portal_spawners_are_filtered() -> None:
    counts = {
        "mob_spawner|skeleton": 0.0016,
        "mob_spawner|spider": 0.0016,
    }
    assert structure_spawners.filter_counts("minecraft:ruined_portal", counts) == {}


def test_trial_chambers_keeps_trial_spawners_but_drops_mob_spawners() -> None:
    counts = {
        "mob_spawner|zombie": 0.8152,
        "mob_spawner|skeleton": 0.3943,
        "trial_spawner|skeleton": 2.7316,
        "trial_spawner|breeze": 2.5044,
    }
    assert structure_spawners.filter_counts("minecraft:trial_chambers", counts) == {
        "trial_spawner|skeleton": 2.7316,
        "trial_spawner|breeze": 2.5044,
    }


def test_real_structure_spawners_are_kept() -> None:
    assert structure_spawners.filter_counts(
        "minecraft:fortress", {"mob_spawner|blaze": 1.6825}
    ) == {"mob_spawner|blaze": 1.6825}
    assert structure_spawners.filter_counts(
        "minecraft:mineshaft",
        {"mob_spawner|cave_spider": 2.1303, "mob_spawner|zombie": 1.7592},
    ) == {"mob_spawner|cave_spider": 2.1303}
    assert structure_spawners.filter_counts(
        "minecraft:bastion_remnant", {"mob_spawner|magma_cube": 0.303}
    ) == {"mob_spawner|magma_cube": 0.303}
    assert structure_spawners.filter_counts(
        "minecraft:mansion", {"mob_spawner|spider": 0.3333}
    ) == {"mob_spawner|spider": 0.3333}
    assert structure_spawners.filter_counts(
        "minecraft:monster_room", {"mob_spawner|zombie": 1.0}
    ) == {"mob_spawner|zombie": 1.0}


def test_filter_counts_ignores_non_dict() -> None:
    assert structure_spawners.filter_counts("minecraft:fortress", None) == {}
    assert structure_spawners.filter_counts("minecraft:fortress", []) == {}


def test_trial_spawner_total_mobs_reads_normal_config(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "spawner_config.jsonl"
    rows = [
        {
            "kind": "spawner_config",
            "payload": {
                "id": "trial_chamber/breeze/normal",
                "tier": "normal",
                "difficulty": {"total_mobs": 2.0},
                "entities": [{"id": "minecraft:breeze"}],
            },
        },
        {
            "kind": "spawner_config",
            "payload": {
                "id": "trial_chamber/melee/husk/normal",
                "tier": "normal",
                "difficulty": {},
                "entities": [{"id": "minecraft:husk"}],
            },
        },
        {
            "kind": "spawner_config",
            "payload": {
                "id": "trial_chamber/breeze/ominous",
                "tier": "ominous",
                "difficulty": {"total_mobs": 99.0},
                "entities": [{"id": "minecraft:breeze"}],
            },
        },
    ]
    path.write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        paths,
        "spawner_config_facts",
        lambda pack, override=None: paths.Resolved(path, paths.LOCAL),
    )
    structure_spawners._trial_totals.cache_clear()
    try:
        assert structure_spawners.trial_spawner_total_mobs("minecraft:breeze", "26.3") == 2.0
        # 缺 total_mobs 时按原版默认 6；ominous 配置不参与普通难度平均。
        assert structure_spawners.trial_spawner_total_mobs("minecraft:husk", "26.3") == 6.0
    finally:
        structure_spawners._trial_totals.cache_clear()
