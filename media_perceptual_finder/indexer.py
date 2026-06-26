from __future__ import annotations

import os
import shutil
import threading
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path

from .archives import ArchiveReader
from .checksum import sha256_file
from .config import MediaPerceptualFinderConfig
from .constants import (
    ARCHIVE_EXTENSIONS,
    COMMON_CACHE_PATH_PARTS,
    DEFAULT_IGNORED_PATH_PARTS,
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
)
from .database import MediaPerceptualFinderDatabase
from .hashing import hash_image, hash_video
from .models import MediaRecord

LogCallback = Callable[[str], None]
CancelCallback = Callable[[], bool]
ProgressCallback = Callable[[int, int, str], None]


@dataclass(slots=True)
class IndexStats:
    scanned: int = 0
    indexed: int = 0
    skipped: int = 0
    errors: int = 0
    cancelled: bool = False
    total_files: int = 0
    processed_files: int = 0
    workers: int = 1


@dataclass(slots=True)
class IndexTaskResult:
    path: Path
    records: list[MediaRecord]
    scanned: int = 0
    skipped: int = 0
    errors: int = 0
    logs: list[str] | None = None


class MediaIndexer:
    def __init__(
        self,
        db: MediaPerceptualFinderDatabase,
        config: MediaPerceptualFinderConfig,
        log: LogCallback | None = None,
        should_cancel: CancelCallback | None = None,
        progress: ProgressCallback | None = None,
    ):
        self.db = db
        self.config = config
        self.log = log or (lambda message: None)
        self.should_cancel = should_cancel or (lambda: False)
        self.progress = progress or (lambda current, total, path: None)
        max_bytes = max(1, config.max_archive_entry_mb) * 1024 * 1024
        self.archive_reader = ArchiveReader(config.seven_zip_path, max_bytes)
        self.checksum_cache: dict[str, MediaRecord] = {}
        self.checksum_cache_lock = threading.Lock()

    def index_roots(self, roots: list[str] | None = None) -> IndexStats:
        stats = IndexStats()
        resolved_roots = [Path(root).expanduser() for root in roots or self.config.scan_roots]
        self.log("Counting candidate files...")
        stats.total_files = sum(self.count_candidates(root) for root in resolved_roots)
        stats.workers = self.worker_count()
        self.checksum_cache = self.db.checksum_cache()
        self.log(f"Loaded {len(self.checksum_cache)} indexed checksum(s)")
        self.log(f"Indexing with {stats.workers} worker thread(s)")
        self._emit_progress(stats, "Ready")
        self.index_paths_parallel(resolved_roots, stats)
        self.db.commit()
        return stats

    def worker_count(self) -> int:
        configured = int(getattr(self.config, "max_index_workers", 0) or 0)
        if configured > 0:
            return max(1, configured)
        return max(1, os.cpu_count() or 1)

    def count_candidates(self, root: Path) -> int:
        if self.should_cancel() or not root.exists() or self.is_ignored_path(root):
            return 0
        if root.is_file():
            return int(self.is_candidate_path(root))
        total = 0
        for current_root, dirnames, filenames in os.walk(root):
            if self.should_cancel():
                return total
            dirnames[:] = [name for name in dirnames if not self.is_ignored_path(Path(current_root) / name)]
            total += sum(1 for filename in filenames if self.is_candidate_path(Path(current_root) / filename))
        return total

    def index_root(self, root: Path, stats: IndexStats) -> None:
        if self._cancelled(stats):
            return
        if not root.exists():
            self.log(f"Missing scan root: {root}")
            stats.errors += 1
            return
        if self.is_ignored_path(root):
            self.log(f"Skipped ignored path: {root}")
            stats.skipped += 1
            return
        if not root.is_dir():
            if root.is_file() and self.is_candidate_path(root):
                self.index_path(root, stats)
                self._mark_processed(stats, root)
            return
        for current_root, dirnames, filenames in os.walk(root):
            if self._cancelled(stats):
                return
            before = len(dirnames)
            dirnames[:] = [name for name in dirnames if not self.is_ignored_path(Path(current_root) / name)]
            stats.skipped += before - len(dirnames)
            for filename in filenames:
                if self._cancelled(stats):
                    return
                path = Path(current_root) / filename
                if self.is_ignored_path(path) or not self.is_candidate_path(path):
                    stats.skipped += 1
                    continue
                self.index_path(path, stats)
                self._mark_processed(stats, path)

    def index_paths_parallel(self, roots: list[Path], stats: IndexStats) -> None:
        max_pending = max(1, stats.workers * 4)
        candidates = self.iter_candidate_paths(roots, stats)
        pending: set[Future[IndexTaskResult]] = set()
        executor = ThreadPoolExecutor(max_workers=stats.workers, thread_name_prefix="mpf-index")
        try:
            while pending or not stats.cancelled:
                while len(pending) < max_pending and not stats.cancelled:
                    try:
                        path = next(candidates)
                    except StopIteration:
                        break
                    if self._cancelled(stats):
                        break
                    stats.scanned += 1
                    if self._skip_unchanged_direct_file(path, stats):
                        self._mark_processed(stats, path)
                        continue
                    pending.add(executor.submit(self.index_path_worker, path))
                if not pending:
                    break
                done, pending = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    if self._cancelled(stats):
                        continue
                    try:
                        result = future.result()
                    except Exception as exc:
                        stats.errors += 1
                        self.log(f"Index worker failed: {exc}")
                        continue
                    self.apply_task_result(result, stats)
                    self._mark_processed(stats, result.path)
            if stats.cancelled:
                for future in pending:
                    future.cancel()
        finally:
            executor.shutdown(wait=True, cancel_futures=True)

    def iter_candidate_paths(self, roots: list[Path], stats: IndexStats):
        for root in roots:
            if self._cancelled(stats):
                return
            if not root.exists():
                self.log(f"Missing scan root: {root}")
                stats.errors += 1
                continue
            if self.is_ignored_path(root):
                self.log(f"Skipped ignored path: {root}")
                stats.skipped += 1
                continue
            if root.is_file():
                if self.is_candidate_path(root):
                    yield root
                continue
            for current_root, dirnames, filenames in os.walk(root):
                if self._cancelled(stats):
                    return
                before = len(dirnames)
                dirnames[:] = [name for name in dirnames if not self.is_ignored_path(Path(current_root) / name)]
                stats.skipped += before - len(dirnames)
                for filename in filenames:
                    path = Path(current_root) / filename
                    if self.is_ignored_path(path) or not self.is_candidate_path(path):
                        stats.skipped += 1
                        continue
                    yield path

    def _skip_unchanged_direct_file(self, path: Path, stats: IndexStats) -> bool:
        if path.suffix.lower() in ARCHIVE_EXTENSIONS:
            return False
        try:
            file_stat = path.stat()
        except OSError as exc:
            self.log(f"Cannot read {path}: {exc}")
            stats.errors += 1
            return True
        if self.db.unchanged(str(path), file_stat.st_size, file_stat.st_mtime):
            stats.skipped += 1
            return True
        return False

    def index_path_worker(self, path: Path) -> IndexTaskResult:
        extension = path.suffix.lower()
        try:
            file_stat = path.stat()
        except OSError as exc:
            return IndexTaskResult(path=path, records=[], errors=1, logs=[f"Cannot read {path}: {exc}"])
        if extension in IMAGE_EXTENSIONS and self.config.index_images:
            record = self.build_file_record(path, "image", file_stat.st_size, file_stat.st_mtime)
            return IndexTaskResult(path=path, records=[record] if record else [], skipped=0 if record else 1)
        if extension in VIDEO_EXTENSIONS and self.config.index_videos:
            record = self.build_file_record(path, "video", file_stat.st_size, file_stat.st_mtime)
            return IndexTaskResult(path=path, records=[record])
        if extension in ARCHIVE_EXTENSIONS and self.config.index_archives:
            return self.build_archive_result(path, file_stat.st_mtime)
        return IndexTaskResult(path=path, records=[], skipped=1)

    def build_file_record(self, path: Path, media_type: str, size: int, modified_time: float) -> MediaRecord | None:
        content_sha256 = sha256_file(path)
        cached = self.cached_checksum_record(content_sha256)
        if cached:
            if media_type == "image" and self.skip_image_size(cached.width, cached.height):
                return None
            return self.record_from_cached_hashes(
                cached=cached,
                media_type=media_type,
                path=str(path),
                archive_path=None,
                archive_entry_path=None,
                size=size,
                modified_time=modified_time,
                extension=path.suffix.lower(),
                content_sha256=content_sha256,
            )
        result = (
            hash_image(path, self.config.max_image_megapixels)
            if media_type == "image"
            else hash_video(path, self.config.ffmpeg_path, self.config.ffprobe_path)
        )
        if media_type == "image" and self.skip_image_size(result.width, result.height):
            return None
        return MediaRecord(
            id=None,
            media_type=media_type,
            path=str(path),
            archive_path=None,
            archive_entry_path=None,
            size=size,
            modified_time=modified_time,
            extension=path.suffix.lower(),
            width=result.width,
            height=result.height,
            duration=result.duration,
            ahash=result.ahash,
            dhash=result.dhash,
            phash=result.phash,
            content_sha256=content_sha256,
        )

    def build_archive_result(self, path: Path, archive_mtime: float) -> IndexTaskResult:
        records: list[MediaRecord] = []
        logs = [f"Scanning archive: {path}"]
        scanned = 0
        skipped = 0
        errors = 0
        for entry in self.archive_reader.iter_media_entries(path):
            scanned += 1
            virtual_path = f"{path}!{entry.entry_path}"
            extracted = self.archive_reader.extract_entry_to_temp(entry)
            if extracted is None:
                logs.append(f"Skipped archive entry: {virtual_path}")
                skipped += 1
                continue
            try:
                content_sha256 = sha256_file(extracted)
                media_type = "image" if entry.extension in IMAGE_EXTENSIONS else "video"
                if not self.should_index_media_type(media_type):
                    skipped += 1
                    continue
                cached = self.cached_checksum_record(content_sha256)
                if cached:
                    cached_record = self.record_from_cached_hashes(
                            cached=cached,
                            media_type=media_type,
                            path=virtual_path,
                            archive_path=str(path),
                            archive_entry_path=entry.entry_path,
                            size=entry.size,
                            modified_time=archive_mtime,
                            extension=entry.extension,
                            content_sha256=content_sha256,
                        )
                    if media_type == "image" and self.skip_image_size(cached_record.width, cached_record.height):
                        skipped += 1
                    else:
                        records.append(cached_record)
                else:
                    result = (
                        hash_image(extracted, self.config.max_image_megapixels)
                        if media_type == "image"
                        else hash_video(extracted, self.config.ffmpeg_path, self.config.ffprobe_path)
                    )
                    if media_type == "image" and self.skip_image_size(result.width, result.height):
                        skipped += 1
                        continue
                    records.append(
                        MediaRecord(
                            id=None,
                            media_type=media_type,
                            path=virtual_path,
                            archive_path=str(path),
                            archive_entry_path=entry.entry_path,
                            size=entry.size,
                            modified_time=archive_mtime,
                            extension=entry.extension,
                            width=result.width,
                            height=result.height,
                            duration=result.duration,
                            ahash=result.ahash,
                            dhash=result.dhash,
                            phash=result.phash,
                            content_sha256=content_sha256,
                        )
                    )
            except OSError as exc:
                errors += 1
                logs.append(f"Failed archive entry {virtual_path}: {exc}")
            finally:
                shutil.rmtree(extracted.parent, ignore_errors=True)
        return IndexTaskResult(path=path, records=records, scanned=scanned, skipped=skipped, errors=errors, logs=logs)

    def apply_task_result(self, result: IndexTaskResult, stats: IndexStats) -> None:
        stats.scanned += result.scanned
        stats.skipped += result.skipped
        stats.errors += result.errors
        for message in result.logs or []:
            self.log(message)
        for record in result.records:
            if record.archive_entry_path and self.db.unchanged(
                record.path,
                record.size,
                record.modified_time,
                record.archive_entry_path,
            ):
                stats.skipped += 1
                continue
            self.db.upsert_media(record)
            if record.content_sha256:
                self.remember_checksum_record(record)
            stats.indexed += 1
            self.commit_periodically(stats)

    def cached_checksum_record(self, content_sha256: str) -> MediaRecord | None:
        with self.checksum_cache_lock:
            return self.checksum_cache.get(content_sha256)

    def remember_checksum_record(self, record: MediaRecord) -> None:
        if not record.content_sha256:
            return
        with self.checksum_cache_lock:
            self.checksum_cache[record.content_sha256] = record

    def record_from_cached_hashes(
        self,
        cached: MediaRecord,
        media_type: str,
        path: str,
        archive_path: str | None,
        archive_entry_path: str | None,
        size: int,
        modified_time: float,
        extension: str,
        content_sha256: str,
    ) -> MediaRecord:
        return MediaRecord(
            id=None,
            media_type=media_type,
            path=path,
            archive_path=archive_path,
            archive_entry_path=archive_entry_path,
            size=size,
            modified_time=modified_time,
            extension=extension,
            width=cached.width,
            height=cached.height,
            duration=cached.duration,
            ahash=cached.ahash,
            dhash=cached.dhash,
            phash=cached.phash,
            content_sha256=content_sha256,
        )

    def index_path(self, path: Path, stats: IndexStats) -> None:
        if self._cancelled(stats):
            return
        if self.is_ignored_path(path):
            stats.skipped += 1
            return
        stats.scanned += 1
        extension = path.suffix.lower()
        try:
            file_stat = path.stat()
        except OSError as exc:
            self.log(f"Cannot read {path}: {exc}")
            stats.errors += 1
            return
        if extension in IMAGE_EXTENSIONS and self.config.index_images:
            self._index_file(path, "image", file_stat.st_size, file_stat.st_mtime, stats)
        elif extension in VIDEO_EXTENSIONS and self.config.index_videos:
            self._index_file(path, "video", file_stat.st_size, file_stat.st_mtime, stats)
        elif extension in ARCHIVE_EXTENSIONS and self.config.index_archives:
            self._index_archive(path, file_stat.st_mtime, stats)

    def _index_file(self, path: Path, media_type: str, size: int, modified_time: float, stats: IndexStats) -> None:
        if self._cancelled(stats):
            return
        if self.db.unchanged(str(path), size, modified_time):
            stats.skipped += 1
            return
        record = self.build_file_record(path, media_type, size, modified_time)
        if record is None:
            stats.skipped += 1
            return
        self.db.upsert_media(record)
        self.remember_checksum_record(record)
        stats.indexed += 1
        self.commit_periodically(stats)

    def _index_archive(self, path: Path, archive_mtime: float, stats: IndexStats) -> None:
        self.log(f"Scanning archive: {path}")
        for entry in self.archive_reader.iter_media_entries(path):
            if self._cancelled(stats):
                return
            stats.scanned += 1
            virtual_path = f"{path}!{entry.entry_path}"
            self._emit_progress(stats, virtual_path)
            if self.db.unchanged(virtual_path, entry.size, archive_mtime, entry.entry_path):
                stats.skipped += 1
                continue
            extracted = self.archive_reader.extract_entry_to_temp(entry)
            if extracted is None:
                self.log(f"Skipped archive entry: {virtual_path}")
                stats.skipped += 1
                continue
            try:
                content_sha256 = sha256_file(extracted)
                media_type = "image" if entry.extension in IMAGE_EXTENSIONS else "video"
                if not self.should_index_media_type(media_type):
                    stats.skipped += 1
                    continue
                cached = self.cached_checksum_record(content_sha256)
                if cached:
                    record = self.record_from_cached_hashes(
                        cached=cached,
                        media_type=media_type,
                        path=virtual_path,
                        archive_path=str(path),
                        archive_entry_path=entry.entry_path,
                        size=entry.size,
                        modified_time=archive_mtime,
                        extension=entry.extension,
                        content_sha256=content_sha256,
                    )
                    if media_type == "image" and self.skip_image_size(record.width, record.height):
                        stats.skipped += 1
                        continue
                else:
                    result = (
                        hash_image(extracted, self.config.max_image_megapixels)
                        if media_type == "image"
                        else hash_video(extracted, self.config.ffmpeg_path, self.config.ffprobe_path)
                    )
                    if media_type == "image" and self.skip_image_size(result.width, result.height):
                        stats.skipped += 1
                        continue
                    record = MediaRecord(
                        id=None,
                        media_type=media_type,
                        path=virtual_path,
                        archive_path=str(path),
                        archive_entry_path=entry.entry_path,
                        size=entry.size,
                        modified_time=archive_mtime,
                        extension=entry.extension,
                        width=result.width,
                        height=result.height,
                        duration=result.duration,
                        ahash=result.ahash,
                        dhash=result.dhash,
                        phash=result.phash,
                        content_sha256=content_sha256,
                    )
                self.db.upsert_media(record)
                self.remember_checksum_record(record)
                stats.indexed += 1
                self.commit_periodically(stats)
            finally:
                shutil.rmtree(extracted.parent, ignore_errors=True)

    def _cancelled(self, stats: IndexStats) -> bool:
        if not self.should_cancel():
            return False
        if not stats.cancelled:
            self.log("Indexing stopped")
        stats.cancelled = True
        return True

    def _mark_processed(self, stats: IndexStats, path: Path) -> None:
        stats.processed_files += 1
        self._emit_progress(stats, str(path))

    def _emit_progress(self, stats: IndexStats, current_path: str) -> None:
        self.progress(stats.processed_files, stats.total_files, current_path)

    def is_candidate_path(self, path: Path) -> bool:
        extension = path.suffix.lower()
        if extension in IMAGE_EXTENSIONS:
            return bool(self.config.index_images)
        if extension in VIDEO_EXTENSIONS:
            return bool(self.config.index_videos)
        if extension in ARCHIVE_EXTENSIONS:
            return bool(self.config.index_archives)
        return False

    def should_index_media_type(self, media_type: str) -> bool:
        if media_type == "image":
            return bool(self.config.index_images)
        if media_type == "video":
            return bool(self.config.index_videos)
        return False

    def is_ignored_path(self, path: Path) -> bool:
        if is_ignored_path(path):
            return True
        if not self.config.skip_common_cache_dirs:
            return False
        return path.name.lower() in COMMON_CACHE_PATH_PARTS

    def commit_periodically(self, stats: IndexStats) -> None:
        interval = int(getattr(self.config, "commit_interval", 0) or 0)
        if interval > 0 and stats.indexed > 0 and stats.indexed % interval == 0:
            self.db.commit()

    def skip_image_size(self, width: int | None, height: int | None) -> bool:
        min_width = int(getattr(self.config, "min_image_width", 0) or 0)
        min_height = int(getattr(self.config, "min_image_height", 0) or 0)
        if min_width <= 0 and min_height <= 0:
            return False
        if width is None or height is None:
            return False
        return width < min_width or height < min_height


def is_ignored_path(path: Path) -> bool:
    return any(part.lower() in DEFAULT_IGNORED_PATH_PARTS for part in path.parts)


def is_candidate_path(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS | ARCHIVE_EXTENSIONS
