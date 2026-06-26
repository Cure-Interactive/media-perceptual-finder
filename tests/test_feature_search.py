from __future__ import annotations

import random
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from media_perceptual_finder.config import MediaPerceptualFinderConfig
from media_perceptual_finder.database import MediaPerceptualFinderDatabase
from media_perceptual_finder.indexer import MediaIndexer
from media_perceptual_finder.search import search_by_image


pytest.importorskip("cv2")


def test_feature_search_finds_resized_crop(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    crop = tmp_path / "crop.jpg"
    unrelated = tmp_path / "unrelated.png"
    make_feature_rich_image(source)
    Image.open(source).crop((120, 90, 430, 390)).resize((220, 212)).save(crop)
    Image.new("RGB", (512, 512), (30, 80, 140)).save(unrelated)

    config = MediaPerceptualFinderConfig(
        scan_roots=[str(source), str(unrelated)],
        database_path=str(tmp_path / "index.sqlite3"),
        max_index_workers=1,
    )
    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        MediaIndexer(db, config).index_roots()
        results = search_by_image(db, crop, limit=5, match_mode="features")
    finally:
        db.close()

    assert results
    assert results[0].record.path == str(source)
    assert results[0].match_type.startswith("features:")
    assert results[0].similarity >= 0.20


def make_feature_rich_image(path: Path) -> None:
    rng = random.Random(1234)
    image = Image.new("RGB", (512, 512), (245, 245, 238))
    draw = ImageDraw.Draw(image)
    for _ in range(220):
        x = rng.randint(20, 492)
        y = rng.randint(20, 492)
        radius = rng.randint(3, 14)
        color = tuple(rng.randint(0, 230) for _ in range(3))
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)
    for _ in range(80):
        x1 = rng.randint(0, 511)
        y1 = rng.randint(0, 511)
        x2 = min(511, max(0, x1 + rng.randint(-90, 90)))
        y2 = min(511, max(0, y1 + rng.randint(-90, 90)))
        color = tuple(rng.randint(0, 230) for _ in range(3))
        draw.line((x1, y1, x2, y2), fill=color, width=rng.randint(1, 4))
    image.save(path)
