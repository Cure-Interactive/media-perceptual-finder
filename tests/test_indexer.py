from __future__ import annotations

import shutil
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from media_perceptual_finder.config import MediaPerceptualFinderConfig
from media_perceptual_finder.database import MediaPerceptualFinderDatabase
from media_perceptual_finder.indexer import IndexStats, MediaIndexer, is_ignored_path


def test_is_ignored_path_matches_recycle_bin_parts() -> None:
    assert is_ignored_path(Path("C:/$Recycle.Bin/example.png"))
    assert is_ignored_path(Path("/home/user/.local/share/Trash/files/example.png"))
    assert not is_ignored_path(Path("/home/user/project/assets/example.png"))


def test_indexer_skips_recycle_bin_paths(tmp_path: Path) -> None:
    normal = tmp_path / "assets"
    recycle = tmp_path / "$Recycle.Bin"
    normal.mkdir()
    recycle.mkdir()
    Image.new("RGB", (8, 8), (255, 0, 0)).save(normal / "keep.png")
    Image.new("RGB", (8, 8), (0, 0, 255)).save(recycle / "skip.png")

    config = MediaPerceptualFinderConfig(scan_roots=[str(tmp_path)], database_path=str(tmp_path / "index.sqlite3"))
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        stats = MediaIndexer(db, config).index_roots()
        records = db.iter_media()
    finally:
        db.close()

    assert stats.indexed == 1
    assert len(records) == 1
    assert records[0].path.endswith("keep.png")


def test_indexer_honors_cancellation(tmp_path: Path) -> None:
    config = MediaPerceptualFinderConfig(scan_roots=[str(tmp_path)], database_path=str(tmp_path / "index.sqlite3"))
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        stats = MediaIndexer(db, config, should_cancel=lambda: True).index_roots()
    finally:
        db.close()

    assert isinstance(stats, IndexStats)
    assert stats.cancelled
    assert stats.scanned == 0


def test_indexer_reports_progress(tmp_path: Path) -> None:
    Image.new("RGB", (8, 8), (255, 0, 0)).save(tmp_path / "one.png")
    Image.new("RGB", (8, 8), (0, 255, 0)).save(tmp_path / "two.png")
    progress: list[tuple[int, int, str]] = []

    config = MediaPerceptualFinderConfig(scan_roots=[str(tmp_path)], database_path=str(tmp_path / "index.sqlite3"))
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        stats = MediaIndexer(db, config, progress=lambda current, total, path: progress.append((current, total, path))).index_roots()
    finally:
        db.close()

    assert stats.total_files == 2
    assert stats.processed_files == 2
    assert progress[0][0:2] == (0, 2)
    assert progress[-1][0:2] == (2, 2)


def test_indexer_uses_configured_worker_count(tmp_path: Path) -> None:
    config = MediaPerceptualFinderConfig(
        scan_roots=[str(tmp_path)],
        database_path=str(tmp_path / "index.sqlite3"),
        max_index_workers=3,
    )
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        stats = MediaIndexer(db, config).index_roots()
    finally:
        db.close()

    assert stats.workers == 3


def test_indexer_stores_content_checksum(tmp_path: Path) -> None:
    Image.new("RGB", (8, 8), (255, 0, 0)).save(tmp_path / "one.png")
    config = MediaPerceptualFinderConfig(scan_roots=[str(tmp_path)], database_path=str(tmp_path / "index.sqlite3"))
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        MediaIndexer(db, config).index_roots()
        records = db.iter_media()
    finally:
        db.close()

    assert len(records) == 1
    assert records[0].content_sha256
    assert len(records[0].content_sha256 or "") == 64


def test_indexer_can_opt_out_of_videos(tmp_path: Path) -> None:
    (tmp_path / "clip.mp4").write_bytes(b"not a real video")
    config = MediaPerceptualFinderConfig(
        scan_roots=[str(tmp_path)],
        database_path=str(tmp_path / "index.sqlite3"),
        index_videos=False,
    )
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        stats = MediaIndexer(db, config).index_roots()
        records = db.iter_media()
    finally:
        db.close()

    assert stats.total_files == 0
    assert records == []


def test_indexer_can_skip_common_cache_dirs(tmp_path: Path) -> None:
    cache_dir = tmp_path / "node_modules"
    cache_dir.mkdir()
    Image.new("RGB", (8, 8), (255, 0, 0)).save(cache_dir / "skip.png")
    Image.new("RGB", (8, 8), (0, 255, 0)).save(tmp_path / "keep.png")
    config = MediaPerceptualFinderConfig(
        scan_roots=[str(tmp_path)],
        database_path=str(tmp_path / "index.sqlite3"),
        skip_common_cache_dirs=True,
    )
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        stats = MediaIndexer(db, config).index_roots()
        records = db.iter_media()
    finally:
        db.close()

    assert stats.indexed == 1
    assert len(records) == 1
    assert records[0].path.endswith("keep.png")


def test_indexer_includes_common_cache_dirs_by_default(tmp_path: Path) -> None:
    cache_dir = tmp_path / "node_modules"
    cache_dir.mkdir()
    Image.new("RGB", (8, 8), (255, 0, 0)).save(cache_dir / "keep-too.png")
    Image.new("RGB", (8, 8), (0, 255, 0)).save(tmp_path / "keep.png")
    config = MediaPerceptualFinderConfig(scan_roots=[str(tmp_path)], database_path=str(tmp_path / "index.sqlite3"))
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        stats = MediaIndexer(db, config).index_roots()
        records = db.iter_media()
    finally:
        db.close()

    assert stats.indexed == 2
    assert len(records) == 2


def test_indexer_can_opt_out_of_small_images(tmp_path: Path) -> None:
    Image.new("RGB", (8, 8), (255, 0, 0)).save(tmp_path / "small.png")
    Image.new("RGB", (80, 80), (0, 255, 0)).save(tmp_path / "large.png")
    config = MediaPerceptualFinderConfig(
        scan_roots=[str(tmp_path)],
        database_path=str(tmp_path / "index.sqlite3"),
        min_image_width=32,
        min_image_height=32,
    )
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        stats = MediaIndexer(db, config).index_roots()
        records = db.iter_media()
    finally:
        db.close()

    assert stats.indexed == 1
    assert len(records) == 1
    assert records[0].path.endswith("large.png")


def test_indexer_reuses_checksum_metadata_for_new_path(tmp_path: Path) -> None:
    source = tmp_path / "one.png"
    duplicate = tmp_path / "copy.png"
    Image.new("RGB", (8, 8), (255, 0, 0)).save(source)
    config = MediaPerceptualFinderConfig(
        scan_roots=[str(source)],
        database_path=str(tmp_path / "index.sqlite3"),
        max_index_workers=1,
    )
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        first = MediaIndexer(db, config).index_roots()
        shutil.copy2(source, duplicate)
        config.scan_roots = [str(duplicate)]
        with patch("media_perceptual_finder.indexer.hash_image", side_effect=AssertionError("hash should be reused")):
            second = MediaIndexer(db, config).index_roots()
        records = db.iter_media()
    finally:
        db.close()

    assert first.indexed == 1
    assert second.indexed == 1
    assert second.errors == 0
    assert len(records) == 2
    assert len({record.content_sha256 for record in records}) == 1
