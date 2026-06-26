from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MediaRecord:
    id: int | None
    media_type: str
    path: str
    archive_path: str | None
    archive_entry_path: str | None
    size: int
    modified_time: float
    extension: str
    width: int | None
    height: int | None
    duration: float | None
    ahash: str | None
    dhash: str | None
    phash: str | None
    content_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class SearchResult:
    record: MediaRecord
    similarity: float
    distance: int
    original_score: float = 0.0
    match_type: str = "hash"
