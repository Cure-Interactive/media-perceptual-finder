from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterable

from .models import MediaRecord

SCHEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS media (
    id INTEGER PRIMARY KEY,
    media_type TEXT NOT NULL,
    path TEXT NOT NULL,
    archive_path TEXT,
    archive_entry_path TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL,
    modified_time REAL NOT NULL,
    extension TEXT NOT NULL,
    width INTEGER,
    height INTEGER,
    duration REAL,
    ahash TEXT,
    dhash TEXT,
    phash TEXT,
    content_sha256 TEXT,
    indexed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(path, archive_entry_path)
);
CREATE INDEX IF NOT EXISTS idx_media_path ON media(path);
CREATE INDEX IF NOT EXISTS idx_media_archive ON media(archive_path, archive_entry_path);
CREATE INDEX IF NOT EXISTS idx_media_type ON media(media_type);
CREATE INDEX IF NOT EXISTS idx_media_hashes ON media(ahash, dhash, phash);
"""


class MediaPerceptualFinderDatabase:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.initialize()

    def initialize(self) -> None:
        self.connection.executescript(SCHEMA)
        self.migrate()
        self.connection.commit()

    def migrate(self) -> None:
        columns = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(media)").fetchall()
        }
        if "content_sha256" not in columns:
            self.connection.execute("ALTER TABLE media ADD COLUMN content_sha256 TEXT")
        self.connection.execute("CREATE INDEX IF NOT EXISTS idx_media_checksum ON media(content_sha256)")

    def close(self) -> None:
        self.connection.close()

    def upsert_media(self, record: MediaRecord) -> None:
        self.connection.execute(
            """
            INSERT INTO media (
                media_type, path, archive_path, archive_entry_path, size, modified_time,
                extension, width, height, duration, ahash, dhash, phash, content_sha256, indexed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(path, archive_entry_path) DO UPDATE SET
                media_type=excluded.media_type,
                archive_path=excluded.archive_path,
                size=excluded.size,
                modified_time=excluded.modified_time,
                extension=excluded.extension,
                width=excluded.width,
                height=excluded.height,
                duration=excluded.duration,
                ahash=excluded.ahash,
                dhash=excluded.dhash,
                phash=excluded.phash,
                content_sha256=excluded.content_sha256,
                indexed_at=CURRENT_TIMESTAMP
            """,
            (
                record.media_type,
                record.path,
                record.archive_path,
                record.archive_entry_path or "",
                record.size,
                record.modified_time,
                record.extension,
                record.width,
                record.height,
                record.duration,
                record.ahash,
                record.dhash,
                record.phash,
                record.content_sha256,
            ),
        )

    def commit(self) -> None:
        self.connection.commit()

    def unchanged(self, path: str, size: int, modified_time: float, archive_entry_path: str | None = None) -> bool:
        row = self.connection.execute(
            """
            SELECT size, modified_time, content_sha256 FROM media
            WHERE path = ? AND archive_entry_path = ?
            """,
            (path, archive_entry_path or ""),
        ).fetchone()
        if not row:
            return False
        return (
            int(row["size"]) == int(size)
            and abs(float(row["modified_time"]) - float(modified_time)) < 0.001
            and bool(row["content_sha256"])
        )

    def iter_media(self, media_types: Iterable[str] | None = None, keyword: str = "") -> list[MediaRecord]:
        clauses: list[str] = []
        params: list[object] = []
        if media_types:
            values = list(media_types)
            clauses.append("media_type IN (" + ",".join("?" for _ in values) + ")")
            params.extend(values)
        if keyword:
            like = f"%{keyword.lower()}%"
            clauses.append(
                "(LOWER(path) LIKE ? OR LOWER(COALESCE(archive_entry_path, '')) LIKE ? OR LOWER(COALESCE(archive_path, '')) LIKE ?)"
            )
            params.extend([like, like, like])
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = self.connection.execute(f"SELECT * FROM media{where}", params).fetchall()
        return [record_from_row(row) for row in rows]

    def checksum_cache(self) -> dict[str, MediaRecord]:
        rows = self.connection.execute(
            """
            SELECT * FROM media
            WHERE content_sha256 IS NOT NULL AND content_sha256 != ''
            ORDER BY indexed_at DESC
            """
        ).fetchall()
        cache: dict[str, MediaRecord] = {}
        for row in rows:
            record = record_from_row(row)
            if record.content_sha256 and record.content_sha256 not in cache:
                cache[record.content_sha256] = record
        return cache

    def count(self) -> int:
        row = self.connection.execute("SELECT COUNT(*) AS count FROM media").fetchone()
        return int(row["count"])


def record_from_row(row: sqlite3.Row) -> MediaRecord:
    return MediaRecord(
        id=row["id"],
        media_type=row["media_type"],
        path=row["path"],
        archive_path=row["archive_path"],
        archive_entry_path=row["archive_entry_path"] or None,
        size=row["size"],
        modified_time=row["modified_time"],
        extension=row["extension"],
        width=row["width"],
        height=row["height"],
        duration=row["duration"],
        ahash=row["ahash"],
        dhash=row["dhash"],
        phash=row["phash"],
        content_sha256=row["content_sha256"],
    )
