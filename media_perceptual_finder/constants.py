from __future__ import annotations

IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".avif",
    ".gif",
    ".bmp",
    ".tiff",
    ".tif",
    ".tga",
}

VIDEO_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".mkv",
    ".webm",
    ".avi",
    ".wmv",
    ".flv",
    ".mpg",
    ".mpeg",
    ".m4v",
}

ARCHIVE_EXTENSIONS = {
    ".zip",
    ".7z",
    ".rar",
    ".tar",
    ".gz",
    ".bz2",
    ".xz",
    ".tgz",
    ".tbz2",
    ".txz",
}

SOURCE_EXTENSION_WEIGHT = {
    ".png": 30,
    ".tiff": 30,
    ".tif": 30,
    ".tga": 28,
    ".webp": 20,
    ".avif": 20,
    ".jpg": 10,
    ".jpeg": 10,
}

THUMBNAIL_TERMS = (
    "thumb",
    "thumbnail",
    "preview",
    "small",
    "lowres",
    "proxy",
    "screen",
)

BACKUP_ARCHIVE_TERMS = (
    "backup",
    "source",
    "original",
    "assets",
    "archive",
    "raw",
    "deliverable",
)

DEFAULT_IGNORED_PATH_PARTS = {
    "$recycle.bin",
    "recycler",
    "recycled",
    ".trash",
    ".trashes",
    "trash",
}

COMMON_CACHE_PATH_PARTS = {
    ".cache",
    ".git",
    ".hg",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".svn",
    ".tox",
    ".venv",
    "__pycache__",
    "cache",
    "caches",
    "node_modules",
    "temp",
    "tmp",
}
