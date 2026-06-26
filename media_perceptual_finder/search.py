from __future__ import annotations

import csv
from pathlib import Path

from .constants import BACKUP_ARCHIVE_TERMS, SOURCE_EXTENSION_WEIGHT, THUMBNAIL_TERMS
from .database import MediaPerceptualFinderDatabase
from .features import feature_match_paths, opencv_available
from .hashing import HashResult, combined_hash_distance, hash_image, similarity_from_distance
from .models import MediaRecord, SearchResult

MATCH_MODES = {"hash", "features", "combined", "crop"}


def search_by_image(
    db: MediaPerceptualFinderDatabase,
    query_image: str | Path,
    keyword: str = "",
    media_types: list[str] | None = None,
    limit: int = 100,
    match_mode: str = "hash",
    min_feature_similarity: float = 0.20,
    prefer_high_resolution: bool = True,
    only_larger_than_query: bool = False,
    max_feature_candidates: int = 0,
) -> list[SearchResult]:
    if match_mode not in MATCH_MODES:
        raise ValueError(f"Unknown match mode: {match_mode}")
    if match_mode == "crop":
        match_mode = "features"
    query = hash_image(query_image)
    records = db.iter_media(media_types, keyword)
    if match_mode == "hash":
        results = rank_similar(records, query, prefer_high_resolution)
        if only_larger_than_query:
            results = filter_larger_than_query(results, query)
        return results[:limit]
    if match_mode == "features":
        return rank_feature_matches(
            records,
            query_image,
            min_feature_similarity,
            prefer_high_resolution,
            only_larger_than_query,
            query,
            max_feature_candidates,
        )[:limit]
    results = rank_combined_matches(
        records,
        query,
        query_image,
        min_feature_similarity,
        prefer_high_resolution,
        only_larger_than_query,
        max_feature_candidates,
    )
    return results[:limit]


def rank_similar(
    records: list[MediaRecord],
    query: HashResult,
    prefer_high_resolution: bool = True,
) -> list[SearchResult]:
    results: list[SearchResult] = []
    for record in records:
        distance = combined_hash_distance(query, record)
        if distance is None:
            continue
        similarity = similarity_from_distance(distance)
        results.append(SearchResult(record=record, similarity=similarity, distance=distance, match_type="hash"))
    results.sort(key=lambda result: search_result_sort_key(result, prefer_high_resolution))
    return results


def rank_combined_matches(
    records: list[MediaRecord],
    query: HashResult,
    query_image: str | Path,
    min_feature_similarity: float = 0.20,
    prefer_high_resolution: bool = True,
    only_larger_than_query: bool = False,
    max_feature_candidates: int = 0,
) -> list[SearchResult]:
    by_path: dict[tuple[str, str | None], SearchResult] = {}
    for result in rank_similar(records, query, prefer_high_resolution):
        by_path[(result.record.path, result.record.archive_entry_path)] = result
    for result in rank_feature_matches(
        records,
        query_image,
        min_feature_similarity,
        prefer_high_resolution,
        only_larger_than_query,
        query,
        max_feature_candidates,
    ):
        key = (result.record.path, result.record.archive_entry_path)
        existing = by_path.get(key)
        if existing is None or result.similarity > existing.similarity:
            by_path[key] = result
    results = list(by_path.values())
    if only_larger_than_query:
        results = filter_larger_than_query(results, query)
    results.sort(key=lambda result: search_result_sort_key(result, prefer_high_resolution))
    return results


def rank_feature_matches(
    records: list[MediaRecord],
    query_image: str | Path,
    min_similarity: float = 0.20,
    prefer_high_resolution: bool = True,
    only_larger_than_query: bool = False,
    query: HashResult | None = None,
    max_candidates: int = 0,
) -> list[SearchResult]:
    if not opencv_available():
        return []
    results: list[SearchResult] = []
    query_path = Path(query_image)
    candidates = [record for record in records if feature_matchable_record(record)]
    if only_larger_than_query and query is not None:
        candidates = [
            record
            for record in candidates
            if pixel_count(record) >= hash_pixel_count(query)
        ]
    candidates.sort(key=lambda record: feature_candidate_sort_key(record, query))
    if max_candidates > 0:
        candidates = candidates[:max_candidates]
    for record in candidates:
        candidate_path = Path(record.path)
        if same_existing_file(query_path, candidate_path):
            continue
        match = feature_match_paths(query_path, candidate_path)
        if match is None or match.similarity < min_similarity:
            continue
        distance = int(round((1.0 - match.similarity) * 1000))
        results.append(
            SearchResult(
                record=record,
                similarity=match.similarity,
                distance=distance,
                match_type=f"features:{match.inliers}/{match.good_matches}",
            )
        )
    results.sort(key=lambda result: search_result_sort_key(result, prefer_high_resolution))
    return results


def feature_matchable_record(record: MediaRecord) -> bool:
    if record.media_type != "image" or record.archive_path or record.archive_entry_path:
        return False
    return Path(record.path).is_file()


def feature_candidate_sort_key(record: MediaRecord, query: HashResult | None) -> tuple[int, int, str]:
    distance = combined_hash_distance(query, record) if query is not None else None
    hash_rank = distance if distance is not None else 10_000
    return (hash_rank, -pixel_count(record), record.path.lower())


def same_existing_file(left: Path, right: Path) -> bool:
    try:
        return left.exists() and right.exists() and left.samefile(right)
    except OSError:
        return False


def search_result_sort_key(
    item: SearchResult,
    prefer_high_resolution: bool = True,
) -> tuple[int, int, float, int, str]:
    if not prefer_high_resolution:
        return (
            -similarity_bucket(item.similarity),
            0,
            -item.similarity,
            -item.record.size,
            item.record.path.lower(),
        )
    return (
        -similarity_bucket(item.similarity),
        -pixel_count(item.record),
        -item.similarity,
        -item.record.size,
        item.record.path.lower(),
    )


def similarity_bucket(similarity: float) -> int:
    return int(max(0.0, min(1.0, similarity)) * 20)


def filter_larger_than_query(results: list[SearchResult], query: HashResult) -> list[SearchResult]:
    query_pixels = hash_pixel_count(query)
    if query_pixels <= 0:
        return results
    return [result for result in results if pixel_count(result.record) >= query_pixels]


def hash_pixel_count(query: HashResult) -> int:
    if not query.width or not query.height:
        return 0
    return int(query.width) * int(query.height)


def keyword_search(
    db: MediaPerceptualFinderDatabase,
    keyword: str,
    media_types: list[str] | None = None,
    sort: str = "path",
    limit: int = 500,
) -> list[MediaRecord]:
    records = db.iter_media(media_types, keyword)
    if sort == "resolution":
        records.sort(key=lambda record: (-pixel_count(record), record.path.lower()))
    elif sort == "file_size":
        records.sort(key=lambda record: (-record.size, record.path.lower()))
    elif sort == "modified":
        records.sort(key=lambda record: (-record.modified_time, record.path.lower()))
    else:
        records.sort(key=lambda record: record.path.lower())
    return records[:limit]


def find_originals(
    db: MediaPerceptualFinderDatabase,
    folder: str | Path,
    limit_per_file: int = 5,
    match_mode: str = "hash",
    min_feature_similarity: float = 0.20,
    prefer_high_resolution: bool = True,
    only_larger_than_query: bool = False,
    max_feature_candidates: int = 0,
) -> dict[str, list[SearchResult]]:
    output: dict[str, list[SearchResult]] = {}
    for path in Path(folder).expanduser().rglob("*"):
        if not path.is_file():
            continue
        results = search_by_image(
            db,
            path,
            limit=50,
            match_mode=match_mode,
            min_feature_similarity=min_feature_similarity,
            prefer_high_resolution=prefer_high_resolution,
            only_larger_than_query=only_larger_than_query,
            max_feature_candidates=max_feature_candidates,
        )
        rescored = [
            SearchResult(
                result.record,
                result.similarity,
                result.distance,
                original_score(result.record, result.similarity),
                result.match_type,
            )
            for result in results
            if str(path) != result.record.path
        ]
        rescored.sort(key=lambda result: (-result.original_score, -result.similarity, result.record.path.lower()))
        if rescored:
            output[str(path)] = rescored[:limit_per_file]
    return output


def original_score(record: MediaRecord, similarity: float) -> float:
    score = similarity * 1000.0
    score += pixel_count(record) / 100_000.0
    score += min(record.size / 1_000_000.0, 100.0)
    score += SOURCE_EXTENSION_WEIGHT.get(record.extension.lower(), 0)
    name = Path(record.archive_entry_path or record.path).name.lower()
    if any(term in name for term in THUMBNAIL_TERMS):
        score -= 60.0
    archive = (record.archive_path or "").lower()
    if archive and any(term in archive for term in BACKUP_ARCHIVE_TERMS):
        score += 40.0
    return score


def pixel_count(record: MediaRecord) -> int:
    if not record.width or not record.height:
        return 0
    return int(record.width) * int(record.height)


def export_search_results(path: str | Path, results: list[SearchResult]) -> None:
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "similarity",
                "distance",
                "original_score",
                "match_type",
                "media_type",
                "path",
                "archive_path",
                "archive_entry_path",
                "width",
                "height",
                "size",
                "modified_time",
                "content_sha256",
            ]
        )
        for result in results:
            record = result.record
            writer.writerow(
                [
                    f"{result.similarity:.4f}",
                    result.distance,
                    f"{result.original_score:.2f}",
                    result.match_type,
                    record.media_type,
                    record.path,
                    record.archive_path or "",
                    record.archive_entry_path or "",
                    record.width or "",
                    record.height or "",
                    record.size,
                    record.modified_time,
                    record.content_sha256 or "",
                ]
            )
