"""Deterministic pre-approval quality checks for Eryxion poster files.

Checks technical integrity and a basic brand-mark signal. This is not a
semantic or aesthetic AI review; a human must still approve every post.
"""
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image, ImageStat

EXPECTED_SIZE = (1080, 1350)
PASS_SCORE = 80


def inspect_creative(image_path):
    path = Path(image_path)
    checks = {}
    score = 0
    blockers = []

    if not path.is_file():
        return {"status": "failed", "score": 0,
                "checks": {"file_exists": False},
                "issues": ["Creative file does not exist."]}

    checks["file_exists"] = True
    score += 10
    try:
        with Image.open(path) as source:
            image_format = source.format
            source.verify()
        with Image.open(path) as source:
            image = source.convert("RGB")
            image.load()
    except Exception as exc:
        return {"status": "failed", "score": score,
                "checks": checks, "issues": [f"Image cannot be decoded: {exc}"]}

    checks["image_decodes"] = True
    score += 15
    checks["format"] = image_format
    checks["dimensions"] = list(image.size)
    checks["correct_dimensions"] = image.size == EXPECTED_SIZE
    if checks["correct_dimensions"]:
        score += 25
    else:
        blockers.append(f"Expected 1080x1350; found {image.width}x{image.height}.")

    checks["file_size_bytes"] = path.stat().st_size
    checks["reasonable_file_size"] = path.stat().st_size >= 30000
    if checks["reasonable_file_size"]:
        score += 10
    else:
        blockers.append("File is unusually small; possible blank or incomplete creative.")

    stats = ImageStat.Stat(image.resize((180, 225)))
    variation = sum(stats.stddev) / 3
    checks["visual_variation"] = round(variation, 2)
    checks["not_blank"] = variation >= 8
    if checks["not_blank"]:
        score += 15
    else:
        blockers.append("Image appears blank or has insufficient visual variation.")

    # The current creative engine places the original gold logo in the top band.
    top = image.crop((0, 35, 1080, 175)).resize((270, 35))
    gold_pixels = sum(
        1 for r, g, b in top.getdata()
        if r > 115 and g > 65 and r > g * 1.12 and b < 150
    )
    checks["top_band_gold_pixels"] = gold_pixels
    checks["brand_mark_signal"] = gold_pixels >= 12
    if checks["brand_mark_signal"]:
        score += 15
    else:
        blockers.append("Gold logo/header signal was not detected in the expected top band.")

    # This records an edge sample for audit/debugging; it is not an aesthetic score.
    edge_sample = image.convert("L").resize((108, 135))
    checks["edge_luminance_mean"] = round(ImageStat.Stat(edge_sample).mean[0], 2)
    score += 10

    issues = blockers[:]
    if score < PASS_SCORE and not issues:
        issues.append(f"Score {score} is below the required {PASS_SCORE}.")

    return {
        "status": "passed" if score >= PASS_SCORE and not blockers else "failed",
        "score": min(100, score),
        "checks": checks,
        "issues": issues,
        "inspected_at": datetime.now(timezone.utc).isoformat()
    }
