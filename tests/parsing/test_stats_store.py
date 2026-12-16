"""统计快照读写：空间测量用 gzip 存储，同时兼容旧的未压缩快照。"""

from __future__ import annotations

import gzip
from pathlib import Path

from bingo_grading.stats.store import SPATIAL_GZ_NAME, SPATIAL_NAME, dump, load

from .. import fixture_stats


def _write(tmp_path: Path):
    store = fixture_stats.build()
    dump(store, tmp_path)
    return store


def test_dump_writes_gzip_and_removes_legacy_plain(tmp_path: Path) -> None:
    (tmp_path / SPATIAL_NAME).write_text("", encoding="utf-8")
    store = _write(tmp_path)
    assert (tmp_path / SPATIAL_GZ_NAME).is_file()
    assert not (tmp_path / SPATIAL_NAME).exists()
    assert load(tmp_path).rows == store.rows


def test_gzip_output_is_deterministic(tmp_path: Path) -> None:
    store = fixture_stats.build()
    dump(store, tmp_path)
    first = (tmp_path / SPATIAL_GZ_NAME).read_bytes()
    dump(store, tmp_path)
    assert (tmp_path / SPATIAL_GZ_NAME).read_bytes() == first


def test_load_accepts_legacy_plain_spatial(tmp_path: Path) -> None:
    store = _write(tmp_path)
    raw = gzip.decompress((tmp_path / SPATIAL_GZ_NAME).read_bytes())
    (tmp_path / SPATIAL_NAME).write_bytes(raw)
    (tmp_path / SPATIAL_GZ_NAME).unlink()
    assert load(tmp_path).rows == store.rows
