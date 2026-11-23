from __future__ import annotations

import json
import os
import platform
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path


def app_dir() -> Path:
    override = os.environ.get("MEDIA_PERCEPTUAL_FINDER_HOME")
    if override:
        return Path(override).expanduser()
    return source_root() / "__cache"


def cache_temp_dir() -> Path:
    path = app_dir() / "temp"
    path.mkdir(parents=True, exist_ok=True)
    return path


def source_root() -> Path:
    return Path(__file__).resolve().parents[1]


@dataclass(slots=True)
class MediaPerceptualFinderConfig:
    scan_roots: list[str] = field(default_factory=list)
    output_dir: str = ""
    seven_zip_path: str = ""
    ffmpeg_path: str = ""
    ffprobe_path: str = ""
    database_path: str = ""
    max_archive_entry_mb: int = 512
    max_index_workers: int = 0
    index_images: bool = True
    index_videos: bool = True
    index_archives: bool = True
    skip_common_cache_dirs: bool = False
    max_image_megapixels: int = 0
    min_image_width: int = 0
    min_image_height: int = 0
    commit_interval: int = 500
    prefer_high_resolution: bool = True
    only_larger_originals: bool = False
    max_feature_candidates: int = 0
    show_result_thumbnails: bool = True

    @classmethod
    def default(cls) -> "MediaPerceptualFinderConfig":
        root = app_dir()
        return cls(
            database_path=str(root / "media-perceptual-finder.sqlite3"),
            output_dir=str(root / "exports"),
            seven_zip_path=detect_executable("7z"),
            ffmpeg_path=detect_executable("ffmpeg"),
            ffprobe_path=detect_executable("ffprobe"),
        )


def detect_executable(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    system = platform.system()
    candidates: list[Path] = []
    if name == "7z":
        if system == "Windows":
            candidates += [
                Path("C:/Program Files/7-Zip/7z.exe"),
                Path("C:/Program Files (x86)/7-Zip/7z.exe"),
            ]
        elif system == "Darwin":
            candidates += [Path("/opt/homebrew/bin/7z"), Path("/usr/local/bin/7z")]
        else:
            candidates += [Path("/usr/bin/7z"), Path("/usr/local/bin/7z")]
    elif name in {"ffmpeg", "ffprobe"}:
        exe = f"{name}.exe" if system == "Windows" else name
        if system == "Windows":
            candidates += [Path("C:/ffmpeg/bin") / exe, Path("C:/Program Files/ffmpeg/bin") / exe]
        elif system == "Darwin":
            candidates += [Path("/opt/homebrew/bin") / name, Path("/usr/local/bin") / name]
        else:
            candidates += [Path("/usr/bin") / name, Path("/usr/local/bin") / name]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return ""


def config_path() -> Path:
    return app_dir() / "config.json"


def load_config(path: Path | None = None) -> MediaPerceptualFinderConfig:
    path = path or config_path()
    default = MediaPerceptualFinderConfig.default()
    if not path.exists():
        return default
    data = json.loads(path.read_text(encoding="utf-8"))
    merged = asdict(default)
    merged.update({key: value for key, value in data.items() if key in merged})
    return MediaPerceptualFinderConfig(**merged)


def save_config(config: MediaPerceptualFinderConfig, path: Path | None = None) -> Path:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), indent=2) + "\n", encoding="utf-8")
    return path
