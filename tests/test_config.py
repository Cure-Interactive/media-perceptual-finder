from __future__ import annotations

from media_perceptual_finder.config import MediaPerceptualFinderConfig, app_dir, cache_temp_dir, source_root


def test_default_storage_is_repo_local_cache() -> None:
    assert app_dir() == source_root() / "_cache"

    default = MediaPerceptualFinderConfig.default()

    assert default.database_path == str(source_root() / "_cache" / "media-perceptual-finder.sqlite3")
    assert default.output_dir == str(source_root() / "_cache" / "exports")


def test_cache_temp_dir_is_inside_repo_cache() -> None:
    temp_dir = cache_temp_dir()

    assert temp_dir == source_root() / "_cache" / "temp"
    assert temp_dir.is_dir()
