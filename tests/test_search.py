from __future__ import annotations

from media_perceptual_finder.models import MediaRecord, SearchResult
from media_perceptual_finder.search import original_score, pixel_count, search_result_sort_key


def record(path: str, extension: str, width: int, height: int, size: int, archive_path: str | None = None) -> MediaRecord:
    return MediaRecord(
        id=None,
        media_type="image",
        path=path,
        archive_path=archive_path,
        archive_entry_path=None,
        size=size,
        modified_time=0,
        extension=extension,
        width=width,
        height=height,
        duration=None,
        ahash="0",
        dhash="0",
        phash="0",
    )


def test_pixel_count() -> None:
    assert pixel_count(record("a.png", ".png", 20, 30, 1)) == 600


def test_original_score_prefers_larger_source_file() -> None:
    small = record("thumb.jpg", ".jpg", 200, 100, 10_000)
    large = record("source.png", ".png", 4000, 3000, 4_000_000, "asset_backup.zip")
    assert original_score(large, 0.9) > original_score(small, 0.95)


def test_search_sort_promotes_resolution_inside_similarity_bucket() -> None:
    small = SearchResult(record("small.jpg", ".jpg", 800, 600, 100_000), 0.949, 3)
    large = SearchResult(record("large.jpg", ".jpg", 4000, 3000, 1_000_000), 0.941, 4)

    assert sorted([small, large], key=search_result_sort_key)[0] is large


def test_search_sort_keeps_much_stronger_match_first() -> None:
    small = SearchResult(record("small.jpg", ".jpg", 800, 600, 100_000), 0.96, 2)
    large = SearchResult(record("large.jpg", ".jpg", 4000, 3000, 1_000_000), 0.70, 19)

    assert sorted([small, large], key=search_result_sort_key)[0] is small
