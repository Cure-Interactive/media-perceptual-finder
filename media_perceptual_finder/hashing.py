from __future__ import annotations

import json
import subprocess
import tempfile
import warnings
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageSequence, UnidentifiedImageError

from .config import cache_temp_dir

try:
    import imagehash
except ModuleNotFoundError:  # pragma: no cover - exercised when optional dependency is absent
    imagehash = None


@dataclass(frozen=True, slots=True)
class HashResult:
    width: int | None
    height: int | None
    duration: float | None
    ahash: str | None
    dhash: str | None
    phash: str | None


def hash_image(path: str | Path, max_megapixels: int = 0) -> HashResult:
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=Image.DecompressionBombWarning)
            warnings.filterwarnings("ignore", message="Palette images with Transparency expressed in bytes.*")
            with Image.open(path) as image:
                width, height = image.size
                if max_megapixels > 0 and (width * height) > max_megapixels * 1_000_000:
                    return HashResult(width=width, height=height, duration=None, ahash=None, dhash=None, phash=None)
                frame = next(ImageSequence.Iterator(image)).convert("RGB")
                return HashResult(
                    width=width,
                    height=height,
                    duration=None,
                    ahash=average_hash(frame),
                    dhash=difference_hash(frame),
                    phash=perceptual_hash(frame),
                )
    except (OSError, UnidentifiedImageError):
        return HashResult(None, None, None, None, None, None)


def hash_video(path: str | Path, ffmpeg_path: str = "", ffprobe_path: str = "") -> HashResult:
    if not ffmpeg_path or not ffprobe_path:
        return HashResult(None, None, None, None, None, None)
    width: int | None = None
    height: int | None = None
    duration: float | None = None
    try:
        probe = subprocess.run(
            [
                ffprobe_path,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,duration",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=30,
        )
        if probe.returncode == 0:
            data = json.loads(probe.stdout or "{}")
            stream = (data.get("streams") or [{}])[0]
            width = int(stream["width"]) if stream.get("width") else None
            height = int(stream["height"]) if stream.get("height") else None
            duration = float(stream["duration"]) if stream.get("duration") else None
    except (OSError, ValueError, json.JSONDecodeError, subprocess.TimeoutExpired):
        pass

    seek = "00:00:01"
    if duration and duration > 4:
        seek = str(max(1.0, duration * 0.2))
    with tempfile.TemporaryDirectory(prefix="media-perceptual-finder-video-", dir=cache_temp_dir()) as temp_dir:
        frame_path = Path(temp_dir) / "frame.jpg"
        try:
            result = subprocess.run(
                [
                    ffmpeg_path,
                    "-y",
                    "-ss",
                    seek,
                    "-i",
                    str(path),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "2",
                    str(frame_path),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=60,
            )
            if result.returncode != 0 or not frame_path.exists():
                return HashResult(width, height, duration, None, None, None)
            image_hash = hash_image(frame_path)
            return HashResult(
                width=width or image_hash.width,
                height=height or image_hash.height,
                duration=duration,
                ahash=image_hash.ahash,
                dhash=image_hash.dhash,
                phash=image_hash.phash,
            )
        except (OSError, subprocess.TimeoutExpired):
            return HashResult(width, height, duration, None, None, None)


def hamming_distance(hash_a: str | None, hash_b: str | None) -> int | None:
    if not hash_a or not hash_b:
        return None
    try:
        return bin(int(hash_a, 16) ^ int(hash_b, 16)).count("1")
    except ValueError:
        return None


def combined_hash_distance(query: HashResult, candidate: object) -> int | None:
    distances = [
        hamming_distance(query.ahash, getattr(candidate, "ahash", None)),
        hamming_distance(query.dhash, getattr(candidate, "dhash", None)),
        hamming_distance(query.phash, getattr(candidate, "phash", None)),
    ]
    valid = [distance for distance in distances if distance is not None]
    if not valid:
        return None
    return int(sum(valid) / len(valid))


def similarity_from_distance(distance: int, max_bits: int = 64) -> float:
    return max(0.0, min(1.0, 1.0 - (distance / max_bits)))


def average_hash(image: Image.Image) -> str:
    if imagehash is not None:
        return str(imagehash.average_hash(image))
    pixels = list(image.convert("L").resize((8, 8), Image.Resampling.LANCZOS).getdata())
    average = sum(pixels) / len(pixels)
    return bits_to_hex(pixel >= average for pixel in pixels)


def difference_hash(image: Image.Image) -> str:
    if imagehash is not None:
        return str(imagehash.dhash(image))
    resized = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(resized.getdata())
    bits = []
    for row in range(8):
        offset = row * 9
        for column in range(8):
            bits.append(pixels[offset + column] > pixels[offset + column + 1])
    return bits_to_hex(bits)


def perceptual_hash(image: Image.Image) -> str:
    if imagehash is not None:
        return str(imagehash.phash(image))
    pixels = list(image.convert("L").resize((8, 8), Image.Resampling.LANCZOS).getdata())
    median = sorted(pixels)[len(pixels) // 2]
    return bits_to_hex(pixel >= median for pixel in pixels)


def bits_to_hex(bits: object) -> str:
    value = 0
    count = 0
    for bit in bits:
        value = (value << 1) | int(bool(bit))
        count += 1
    width = max(1, count // 4)
    return f"{value:0{width}x}"
