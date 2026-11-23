from __future__ import annotations

from media_perceptual_finder.config import MediaPerceptualFinderConfig, app_dir, cache_temp_dir, source_root


def test_default_storage_is_repo_local_cache() -> None:
    assert app_dir() == source_root() / "__cache"

    default = MediaPerceptualFinderConfig.default()

    assert default.database_path == str(source_root() / "__cache" / "media-perceptual-finder.sqlite3")
    assert default.output_dir == str(source_root() / "__cache" / "exports")
    assert default.index_images
    assert default.index_videos
    assert default.index_archives
    assert not default.skip_common_cache_dirs
    assert default.max_image_megapixels == 0
    assert default.min_image_width == 0
    assert default.min_image_height == 0
    assert default.max_feature_candidates == 0
    assert not default.only_larger_originals
    assert default.show_result_thumbnails


def test_cache_temp_dir_is_inside_repo_cache() -> None:
    temp_dir = cache_temp_dir()

    assert temp_dir == source_root() / "__cache" / "temp"
    assert temp_dir.is_dir()
