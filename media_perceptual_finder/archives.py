from __future__ import annotations

import subprocess
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .config import cache_temp_dir
from .constants import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS


@dataclass(frozen=True, slots=True)
class ArchiveEntry:
    archive_path: Path
    entry_path: str
    size: int
    modified_time: float
    extension: str


class ArchiveReader:
    def __init__(self, seven_zip_path: str = "", max_entry_bytes: int = 512 * 1024 * 1024):
        self.seven_zip_path = seven_zip_path
        self.max_entry_bytes = max_entry_bytes

    def iter_media_entries(self, archive_path: Path) -> Iterator[ArchiveEntry]:
        suffix = archive_path.suffix.lower()
        if suffix == ".zip":
            yield from self._iter_zip(archive_path)
            return
        if suffix in {".tar", ".gz", ".bz2", ".xz", ".tgz", ".tbz2", ".txz"} and tarfile.is_tarfile(archive_path):
            yield from self._iter_tar(archive_path)
            return
        if self.seven_zip_path:
            yield from self._iter_7z(archive_path)

    def extract_entry_to_temp(self, entry: ArchiveEntry) -> Path | None:
        if entry.size > self.max_entry_bytes:
            return None
        temp_dir = Path(tempfile.mkdtemp(prefix="media-perceptual-finder-archive-", dir=cache_temp_dir()))
        output = temp_dir / Path(entry.entry_path).name
        suffix = entry.archive_path.suffix.lower()
        try:
            if suffix == ".zip":
                with zipfile.ZipFile(entry.archive_path) as archive:
                    with archive.open(entry.entry_path) as source, output.open("wb") as target:
                        target.write(source.read())
                return output
            if tarfile.is_tarfile(entry.archive_path):
                with tarfile.open(entry.archive_path) as archive:
                    member = archive.getmember(entry.entry_path)
                    source = archive.extractfile(member)
                    if source is None:
                        return None
                    with source, output.open("wb") as target:
                        target.write(source.read())
                return output
            if self.seven_zip_path:
                result = subprocess.run(
                    [self.seven_zip_path, "e", "-so", str(entry.archive_path), entry.entry_path],
                    capture_output=True,
                    check=False,
                    timeout=120,
                )
                if result.returncode == 0 and result.stdout:
                    output.write_bytes(result.stdout)
                    return output
        except (OSError, KeyError, zipfile.BadZipFile, tarfile.TarError, subprocess.TimeoutExpired):
            return None
        return None

    def _iter_zip(self, archive_path: Path) -> Iterator[ArchiveEntry]:
        try:
            with zipfile.ZipFile(archive_path) as archive:
                archive_mtime = archive_path.stat().st_mtime
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    extension = Path(info.filename).suffix.lower()
                    if extension not in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
                        continue
                    yield ArchiveEntry(archive_path, info.filename, info.file_size, archive_mtime, extension)
        except (OSError, zipfile.BadZipFile):
            return

    def _iter_tar(self, archive_path: Path) -> Iterator[ArchiveEntry]:
        try:
            with tarfile.open(archive_path) as archive:
                archive_mtime = archive_path.stat().st_mtime
                for member in archive.getmembers():
                    if not member.isfile():
                        continue
                    extension = Path(member.name).suffix.lower()
                    if extension not in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
                        continue
                    yield ArchiveEntry(archive_path, member.name, member.size, archive_mtime, extension)
        except (OSError, tarfile.TarError):
            return

    def _iter_7z(self, archive_path: Path) -> Iterator[ArchiveEntry]:
        try:
            result = subprocess.run(
                [self.seven_zip_path, "l", "-slt", str(archive_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired):
            return
        if result.returncode != 0:
            return
        archive_mtime = archive_path.stat().st_mtime
        current: dict[str, str] = {}
        for line in result.stdout.splitlines() + [""]:
            if not line.strip():
                yield from self._entry_from_7z_block(archive_path, archive_mtime, current)
                current = {}
                continue
            if " = " in line:
                key, value = line.split(" = ", 1)
                current[key] = value

    def _entry_from_7z_block(
        self, archive_path: Path, archive_mtime: float, current: dict[str, str]
    ) -> Iterator[ArchiveEntry]:
        path = current.get("Path", "")
        if not path or current.get("Folder", "-") == "+":
            return
        extension = Path(path).suffix.lower()
        if extension not in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
            return
        try:
            size = int(current.get("Size", "0") or 0)
        except ValueError:
            size = 0
        yield ArchiveEntry(archive_path, path, size, archive_mtime, extension)
