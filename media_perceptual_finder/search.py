from __future__ import annotations

import csv
from pathlib import Path

from .constants import BACKUP_ARCHIVE_TERMS, SOURCE_EXTENSION_WEIGHT, THUMBNAIL_TERMS
from .database import MediaPerceptualFinderDatabase
from .hashing import HashResult, combined_hash_distance, hash_image, similarity_from_distance
from .models import MediaRecord, SearchResult


def search_by_image(
    db: MediaPerceptualFinderDatabase,
    query_image: str | Path,
    keyword: str = "",
    media_types: list[str] | None = None,
    limit: int = 100,
) -> list[SearchResult]:
    query = hash_image(query_image)
    return rank_similar(db.iter_media(media_types, keyword), query)[:limit]


def rank_similar(records: list[MediaRecord], query: HashResult) -> list[SearchResult]:
    results: list[SearchResult] = []
    for record in records:
        distance = combined_hash_distance(query, record)
        if distance is None:
            continue
        similarity = similarity_from_distance(distance)
        results.append(SearchResult(record=record, similarity=similarity, distance=distance))
    results.sort(
        key=lambda item: (
            -item.similarity,
            -pixel_count(item.record),
            -item.record.size,
            item.record.path.lower(),
        )
    )
    return results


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
    db: MediaPerceptualFinderDatabase, folder: str | Path, limit_per_file: int = 5
) -> dict[str, list[SearchResult]]:
    output: dict[str, list[SearchResult]] = {}
    for path in Path(folder).expanduser().rglob("*"):
        if not path.is_file():
            continue
        results = search_by_image(db, path, limit=50)
        rescored = [
            SearchResult(result.record, result.similarity, result.distance, original_score(result.record, result.similarity))
            for result in results
            if str(path) != result.record.path
        ]
        rescored.sort(key=lambda result: (-result.original_score, -result.similarity, result.record.path.lower()))
        if rescored:
            output[str(path)] = rescored[:limit_per_file]
    return output


def original_score(record: MediaRecord, similarity: float) -> float:
    score = similarity * 1000.0
    score += pixel_count(record) / 1_000_000.0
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
