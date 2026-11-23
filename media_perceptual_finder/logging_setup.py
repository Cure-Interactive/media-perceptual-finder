from __future__ import annotations

import logging
import os
import sys
from datetime import datetime
from pathlib import Path

LOGGER_NAME = "media_perceptual_finder"


def configure_logging(mode: str) -> Path:
    log_dir = log_directory()
    log_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = log_dir / f"media-perceptual-finder-{timestamp}-{safe_mode(mode)}.log"

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.info("Logging started: %s", log_path)

    def exception_hook(exc_type, exc_value, traceback):
        logger.critical("Uncaught exception", exc_info=(exc_type, exc_value, traceback))
        sys.__excepthook__(exc_type, exc_value, traceback)

    sys.excepthook = exception_hook
    return log_path


def get_logger(name: str = "") -> logging.Logger:
    suffix = f".{name}" if name else ""
    return logging.getLogger(f"{LOGGER_NAME}{suffix}")


def log_directory() -> Path:
    override = os.environ.get("MEDIA_PERCEPTUAL_FINDER_LOG_DIR")
    if override:
        return Path(override).expanduser()
    return source_root() / "__log"


def source_root() -> Path:
    return Path(__file__).resolve().parents[1]


def safe_mode(mode: str) -> str:
    clean = "".join(character if character.isalnum() or character in {"-", "_"} else "-" for character in mode)
    return clean.strip("-") or "run"
