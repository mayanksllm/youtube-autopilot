"""
recipe_logger.py
----------------
Logs per-video recipe metadata to data/videos/<video_id>.json.

Each JSON file captures the full "recipe" used to produce a Short so that
the feedback loop can correlate production choices with performance later.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Root of the repo (same directory as this file)
_REPO_ROOT = Path(__file__).parent
_VIDEOS_DIR = _REPO_ROOT / "data" / "videos"


def _derive_color_palette(bundle: dict) -> str:
    """
    Infer a human-readable color palette name from the caption_style entry.

    Maps the font_color / stroke_color / highlight colours to one of the four
    approved palette names:
        white_yellow | white_green | yellow_white | white_cyan

    Falls back to "unknown" if the colour signature is not recognised.
    """
    caption_style: dict = bundle.get("caption_style", {})
    font_color: list = caption_style.get("font_color", [])
    stroke_color: list = caption_style.get("stroke_color", [])  # noqa: F841 – kept for future use

    # Normalise to tuples so we can compare
    font = tuple(font_color[:3]) if len(font_color) >= 3 else ()

    # The highlight colour is encoded in the caption_style name when present,
    # or we fall back to analysing stroke_color as an approximation.
    name: str = caption_style.get("name", "").lower()

    if "white_yellow" in name or "white/yellow" in name:
        return "white_yellow"
    if "white_green" in name or "white/green" in name:
        return "white_green"
    if "yellow_white" in name or "yellow/white" in name:
        return "yellow_white"
    if "white_cyan" in name or "white/cyan" in name:
        return "white_cyan"

    # Fallback: guess from font_color
    if font == (255, 255, 255):
        return "white_yellow"   # most common default
    if font == (255, 255, 0):
        return "yellow_white"

    return "unknown"


def log_recipe(
    video_id: str,
    topic_data: dict,
    script_data: dict,
    bundle: dict,
    script_length_sec: float,
    youtube_video_id: Optional[str] = None,
) -> Path:
    """
    Persist the production recipe for one video to disk.

    Parameters
    ----------
    video_id:
        Local identifier for this run – either the YouTube video ID (after a
        successful upload) or ``"dry_run_<timestamp>"`` for dry runs.
    topic_data:
        Dict from the topic generator; must contain at least ``"topic"``.
    script_data:
        Dict from the script generator; may contain ``"ending_type"``.
    bundle:
        Full variety bundle as documented in ``yt_variety.py``.
    script_length_sec:
        Actual rendered video duration in seconds (float).
    youtube_video_id:
        The real YouTube video ID when known, or ``None``.

    Returns
    -------
    Path
        Absolute path to the written JSON file.
    """
    _VIDEOS_DIR.mkdir(parents=True, exist_ok=True)

    caption_style: dict = bundle.get("caption_style", {})

    recipe: dict = {
        "video_id": video_id,
        "topic": topic_data.get("topic", ""),
        "hook_type": bundle.get("hook_format", {}).get("id", ""),
        "script_length_sec": round(float(script_length_sec), 3),
        "subtitle_style": {
            "font": caption_style.get("name", ""),
            "color_palette": _derive_color_palette(bundle),
            "highlight_mode": "word_by_word",
        },
        "voice": bundle.get("voice", {}).get("voice_id", ""),
        "visual_style": bundle.get("visual_style", {}).get("id", ""),
        "ending_type": script_data.get("ending_type", "loop_ending"),
        "upload_time_utc": datetime.now(timezone.utc).isoformat(),
        "youtube_video_id": youtube_video_id,
        "category": bundle.get("category", {}).get("id", ""),
        "music_mood": bundle.get("music_mood", {}).get("id", ""),
        "camera_move": bundle.get("camera_move", {}).get("id", ""),
    }

    out_path = _VIDEOS_DIR / f"{video_id}.json"
    out_path.write_text(json.dumps(recipe, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("Recipe logged → %s", out_path)
    return out_path
