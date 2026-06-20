from __future__ import annotations

import csv
import platform
import shutil
import subprocess
from pathlib import Path

from .archives import ArchiveEntry, ArchiveReader
from .models import MediaRecord


def open_containing_folder(record: MediaRecord) -> None:
    target = Path(record.archive_path or record.path)
    folder = target.parent
    system = platform.system()
    if system == "Windows":
        subprocess.Popen(["explorer", str(folder)])
    elif system == "Darwin":
        subprocess.Popen(["open", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])


def copy_records(records: list[MediaRecord], output_dir: str | Path, archive_reader: ArchiveReader) -> Path:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    log_path = output / "media-perceptual-finder-copy-log.csv"
    with log_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source", "destination", "status", "message"])
        for record in records:
            destination = output / safe_output_name(record)
            try:
                if record.archive_path and record.archive_entry_path:
                    entry = ArchiveEntry(
                        Path(record.archive_path),
                        record.archive_entry_path,
                        record.size,
                        record.modified_time,
                        record.extension,
                    )
                    extracted = archive_reader.extract_entry_to_temp(entry)
                    if extracted is None:
                        writer.writerow([record.path, "", "skipped", "could not extract"])
                        continue
                    try:
                        shutil.copy2(extracted, destination)
                    finally:
                        shutil.rmtree(extracted.parent, ignore_errors=True)
                else:
                    shutil.copy2(record.path, destination)
                writer.writerow([record.path, str(destination), "copied", ""])
            except OSError as exc:
                writer.writerow([record.path, str(destination), "error", str(exc)])
    return log_path


def safe_output_name(record: MediaRecord) -> str:
    if record.archive_entry_path:
        stem = Path(record.archive_path or "archive").stem
        return f"{stem}__{Path(record.archive_entry_path).name}"
    return Path(record.path).name
