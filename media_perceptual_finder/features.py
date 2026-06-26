from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

try:
    import cv2
    import numpy as np
except ModuleNotFoundError:  # pragma: no cover - exercised when optional dependency is absent
    cv2 = None
    np = None


@dataclass(frozen=True, slots=True)
class FeatureMatch:
    similarity: float
    good_matches: int
    inliers: int


def opencv_available() -> bool:
    return cv2 is not None and np is not None


def feature_match_paths(query_path: str | Path, candidate_path: str | Path) -> FeatureMatch | None:
    if not opencv_available():
        return None
    query = read_grayscale_image(query_path)
    candidate = read_grayscale_image(candidate_path)
    if query is None or candidate is None:
        return None
    return feature_match_images(query, candidate)


def feature_match_images(query, candidate) -> FeatureMatch | None:
    if not opencv_available():
        return None
    detector = cv2.ORB_create(nfeatures=2000, scaleFactor=1.2, nlevels=8)
    query_keypoints, query_descriptors = detector.detectAndCompute(query, None)
    candidate_keypoints, candidate_descriptors = detector.detectAndCompute(candidate, None)
    if query_descriptors is None or candidate_descriptors is None:
        return None
    if len(query_keypoints) < 8 or len(candidate_keypoints) < 8:
        return None

    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    pairs = matcher.knnMatch(query_descriptors, candidate_descriptors, k=2)
    good = []
    for pair in pairs:
        if len(pair) < 2:
            continue
        first, second = pair
        if first.distance < 0.75 * second.distance:
            good.append(first)
    if len(good) < 8:
        return FeatureMatch(0.0, len(good), 0)

    query_points = np.float32([query_keypoints[match.queryIdx].pt for match in good]).reshape(-1, 1, 2)
    candidate_points = np.float32([candidate_keypoints[match.trainIdx].pt for match in good]).reshape(-1, 1, 2)
    _homography, mask = cv2.findHomography(query_points, candidate_points, cv2.RANSAC, 5.0)
    inliers = int(mask.ravel().sum()) if mask is not None else 0
    if inliers < 6:
        return FeatureMatch(0.0, len(good), inliers)

    inlier_ratio = inliers / max(1, len(good))
    query_support = inliers / max(1, len(query_keypoints))
    candidate_support = inliers / max(1, len(candidate_keypoints))
    match_strength = min(1.0, inliers / 45.0)
    crop_support = min(1.0, max(query_support, candidate_support) * 6.0)
    similarity = (0.55 * match_strength) + (0.30 * inlier_ratio) + (0.15 * crop_support)
    return FeatureMatch(max(0.0, min(1.0, similarity)), len(good), inliers)


def read_grayscale_image(path: str | Path):
    if not opencv_available():
        return None
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
