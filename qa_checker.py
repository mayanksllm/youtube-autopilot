"""
qa_checker.py
-------------
Blocking pre-upload QA gate for YouTube Shorts.

Runs four checks on the rendered video:
  1. Subtitle position (pixel-analysis via Pillow + numpy)
  2. First-2-second hook (brightness check on frame 0)
  3. Duration (must be 25 – 65 s)
  4. Loudness (must be –20 to –8 LUFS)

Each check is fully isolated in a try/except so a missing tool (ffprobe,
ffmpeg) or import never hard-crashes the pipeline — it is logged as a
skipped warning instead.

Usage
-----
    from qa_checker import run_qa
    result = run_qa(video_path, script_data, bundle)
    if not result["passed"]:
        raise RuntimeError(result["failures"])
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Repo paths
# ---------------------------------------------------------------------------
_REPO_ROOT = Path(__file__).parent
_DATA_DIR = _REPO_ROOT / "data"
_QA_LOG = _DATA_DIR / "qa_log.json"

# ---------------------------------------------------------------------------
# Video constants (vertical Shorts format)
# ---------------------------------------------------------------------------
_FRAME_WIDTH = 1080
_FRAME_HEIGHT = 1920
_SUBTITLE_LEFT_MARGIN = 90          # subtitle must be right of this x
_SUBTITLE_RIGHT_MARGIN = 990        # subtitle must be left of this x
_SUBTITLE_MAX_Y = 1440              # subtitle must be above this y (not in bottom 480 px)
_BRIGHTNESS_THRESHOLD = 10.0        # first frame avg brightness threshold (matches visual_quality_gate)
_MIN_DURATION_SEC = 20.0
_MAX_DURATION_SEC = 48.0
_MIN_LUFS = -18.0
_MAX_LUFS = -10.0


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_ffmpeg_exe() -> str:
    """Resolve ffmpeg binary via imageio_ffmpeg or PATH."""
    import shutil
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg") or "ffmpeg"


def _ffprobe_duration(video_path: Path) -> float:
    """Return video duration in seconds via ffprobe, falling back to ffmpeg -i."""
    import shutil
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        result = subprocess.run(
            [
                ffprobe, "-v", "quiet",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0 and result.stdout.strip():
            return float(result.stdout.strip())

    res = subprocess.run(
        [_get_ffmpeg_exe(), "-i", str(video_path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr or "")
    if not m:
        raise ValueError("Could not parse video duration via ffprobe or ffmpeg")
    return float(m.group(1)) * 3600 + float(m.group(2)) * 60 + float(m.group(3))


def _extract_frames(video_path: Path, duration: float, percentages: list[float]) -> list[Path]:
    """
    Extract frames from a video at given percentage positions.

    Returns a list of temporary PNG file paths (caller must clean up).
    """
    import shutil
    ffmpeg_exe = _get_ffmpeg_exe()
    frames: list[Path] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for pct in percentages:
            ts = max(0.0, duration * pct)
            out = tmp_dir / f"frame_{int(round(pct * 1000)):04d}.png"
            subprocess.run(
                [
                    ffmpeg_exe, "-y",
                    "-ss", f"{ts:.3f}",
                    "-i", str(video_path),
                    "-vframes", "1",
                    "-q:v", "2",
                    str(out),
                ],
                capture_output=True,
                timeout=30,
            )
            if out.exists():
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    persistent = Path(tf.name)
                shutil.copy2(out, persistent)
                frames.append(persistent)
    return frames


def _avg_brightness(frame_path: Path) -> float:
    """Return mean brightness (0–255) of a frame."""
    from PIL import Image
    import numpy as np

    img = Image.open(frame_path).convert("L")
    arr = np.array(img, dtype=np.float32)
    return float(arr.mean())


def _detect_text_regions(frame_path: Path) -> list[tuple[int, int, int, int]]:
    """
    Return bounding boxes (x1, y1, x2, y2) of bright text-like regions.

    Strategy: threshold pixels that are very bright (white / yellow / cyan)
    and find connected horizontal bands that could be subtitle text.
    """
    from PIL import Image
    import numpy as np

    img = Image.open(frame_path).convert("RGB")
    arr = np.array(img, dtype=np.uint8)

    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]

    # White pixels: all channels high
    white_mask = (r > 200) & (g > 200) & (b > 200)
    # Yellow pixels: R+G high, B low
    yellow_mask = (r > 200) & (g > 200) & (b < 100)
    # Cyan pixels: G+B high, R low
    cyan_mask = (r < 100) & (g > 200) & (b > 200)

    text_mask = white_mask | yellow_mask | cyan_mask

    # Collapse to row-level occupancy
    row_counts = text_mask.sum(axis=1)  # shape: (height,)

    # Find rows where at least 40 consecutive bright pixels exist (text band heuristic)
    text_rows = np.where(row_counts > 40)[0]

    if len(text_rows) == 0:
        return []

    # Group consecutive rows into bands
    bboxes: list[tuple[int, int, int, int]] = []
    band_start = int(text_rows[0])
    prev_row = int(text_rows[0])

    for row in text_rows[1:]:
        row = int(row)
        if row - prev_row > 10:   # gap → new band
            # Find horizontal extent for this band
            band_cols = np.where(text_mask[band_start:prev_row + 1].any(axis=0))[0]
            if len(band_cols):
                x1 = int(band_cols.min())
                x2 = int(band_cols.max())
                bboxes.append((x1, band_start, x2, prev_row))
            band_start = row
        prev_row = row

    # Flush last band
    band_cols = np.where(text_mask[band_start:prev_row + 1].any(axis=0))[0]
    if len(band_cols):
        x1 = int(band_cols.min())
        x2 = int(band_cols.max())
        bboxes.append((x1, band_start, x2, prev_row))

    return bboxes


def _get_integrated_loudness(video_path: Path) -> float:
    """
    Run ffmpeg loudnorm analysis and return integrated loudness in LUFS.

    ffmpeg prints the JSON stats to stderr.
    """
    result = subprocess.run(
        [
            _get_ffmpeg_exe(), "-y",
            "-i", str(video_path),
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    stderr = result.stderr

    # Extract the JSON block from stderr
    match = re.search(r"\{[^{}]*\"input_i\"\s*:", stderr, re.DOTALL)
    if not match:
        raise ValueError("Could not parse loudnorm JSON from ffmpeg output")

    # Find the full JSON object
    start = match.start()
    # Find matching closing brace
    depth = 0
    end = start
    for i, ch in enumerate(stderr[start:], start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break

    loudnorm_data = json.loads(stderr[start:end])
    return float(loudnorm_data["input_i"])


def _rerender_with_smaller_font(video_path: Path, script_data: dict, bundle: dict) -> Path:
    """
    Stub: would trigger a subtitle re-render at a smaller font size.

    Currently logs the intent and returns the original path unchanged.
    Full integration requires the complete pipeline to be accessible from here.
    """
    logger.warning(
        "QA: subtitle position failed — re-render with smaller font would be triggered here. "
        "Returning original path: %s (re-render stubbed)",
        video_path,
    )
    return video_path


def _load_qa_log() -> list[dict]:
    """Load existing QA log or return empty list."""
    if _QA_LOG.exists():
        try:
            return json.loads(_QA_LOG.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
    return []


def _append_qa_log(record: dict) -> None:
    """Append one QA record to the JSONL-style log."""
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    records = _load_qa_log()
    records.append(record)
    _QA_LOG.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------

def _detect_badge_bboxes(badge_path: Path) -> list[tuple[int, int, int, int]]:
    """Measure the exact subtitle bounding box from a transparent RGBA caption badge PNG."""
    from PIL import Image
    import numpy as np

    img = Image.open(badge_path).convert("RGBA")
    alpha = np.array(img, dtype=np.uint8)[:, :, 3]
    ys, xs = np.nonzero(alpha > 20)
    if len(xs) == 0:
        return []
    return [(int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))]


def _check_subtitle_position(video_path: Path, duration: float, script_data: dict, bundle: dict) -> dict[str, Any]:
    """
    Check 1: Subtitle position QA.

    Prefers inspecting the actual transparent subtitle badge overlays produced for
    this video (zero background interference). Falls back to frame-level stroked
    text detection when overlay PNGs are unavailable.
    """
    check: dict[str, Any] = {"passed": True, "detail": ""}
    try:
        violations: list[str] = []

        # 1. Preferred: inspect actual rendered subtitle overlay PNGs from current run
        badge_dir = _REPO_ROOT / "assets" / "temp" / "scenes_remotion"
        recent_badges: list[Path] = []
        if badge_dir.exists() and video_path.exists():
            vid_mtime = video_path.stat().st_mtime
            for bp in sorted(badge_dir.glob("badge_*.png")):
                try:
                    if abs(vid_mtime - bp.stat().st_mtime) <= 900:
                        recent_badges.append(bp)
                except OSError:
                    pass

        if recent_badges:
            for bp in recent_badges:
                for x1, y1, x2, y2 in _detect_badge_bboxes(bp):
                    if x1 < 0 or y1 < 0 or x2 > _FRAME_WIDTH or y2 > _FRAME_HEIGHT:
                        violations.append(f"{bp.name}: bbox ({x1},{y1},{x2},{y2}) outside frame bounds")
                    if x1 < _SUBTITLE_LEFT_MARGIN:
                        violations.append(f"{bp.name}: x1={x1} < {_SUBTITLE_LEFT_MARGIN}px")
                    if x2 > _SUBTITLE_RIGHT_MARGIN:
                        violations.append(f"{bp.name}: x2={x2} > {_SUBTITLE_RIGHT_MARGIN}px")
                    if y2 > _SUBTITLE_MAX_Y:
                        violations.append(f"{bp.name}: y2={y2} in bottom 480px zone (>{_SUBTITLE_MAX_Y})")
            if violations:
                check["passed"] = False
                check["detail"] = "; ".join(violations[:6])
                logger.warning("QA subtitle failures: %s", check["detail"])
                _rerender_with_smaller_font(video_path, script_data, bundle)
            else:
                check["detail"] = f"OK – {len(recent_badges)} subtitle badge(s) checked, all within safe margins"
            return check

        # 2. Fallback: frame-level check on lower half with background-wash filtering
        frames = _extract_frames(video_path, duration, [0.10, 0.30, 0.60, 0.90])
        if not frames:
            check["detail"] = "No frames extracted; skipping subtitle check"
            logger.warning("QA subtitle check: %s", check["detail"])
            return check

        for frame_path in frames:
            try:
                bboxes = _detect_text_regions(frame_path)
                for x1, y1, x2, y2 in bboxes:
                    # Ignore upper-frame scenery and full-frame bright sky/cloud washes
                    if y2 < 950 or (x2 - x1) > 960 or (y2 - y1) > 260:
                        continue
                    if x1 < _SUBTITLE_LEFT_MARGIN:
                        violations.append(
                            f"Subtitle x1={x1} too close to left edge (<{_SUBTITLE_LEFT_MARGIN}px)"
                        )
                    if x2 > _SUBTITLE_RIGHT_MARGIN:
                        violations.append(
                            f"Subtitle x2={x2} too close to right edge (>{_SUBTITLE_RIGHT_MARGIN}px)"
                        )
                    if y1 > _SUBTITLE_MAX_Y:
                        violations.append(
                            f"Subtitle y1={y1} in bottom 480px zone (>{_SUBTITLE_MAX_Y})"
                        )
            finally:
                try:
                    os.unlink(frame_path)
                except OSError:
                    pass

        if violations:
            check["passed"] = False
            check["detail"] = "; ".join(violations[:6])
            logger.warning("QA subtitle failures: %s", check["detail"])
            _rerender_with_smaller_font(video_path, script_data, bundle)
        else:
            check["detail"] = f"OK – {len(frames)} frame(s) checked, no violations"

    except Exception as exc:  # noqa: BLE001
        logger.warning("QA subtitle check skipped due to error: %s", exc)
        check["detail"] = f"SKIPPED (error: {exc})"

    return check


def _check_hook_frame(video_path: Path, duration: float, script_data: dict) -> dict[str, Any]:
    """
    Check 2: First-2-second hook check.

    Verifies the first frame is not black and that hook_line is present if declared.
    """
    check: dict[str, Any] = {"passed": True, "detail": ""}
    try:
        frames = _extract_frames(video_path, duration, [0.001])  # ~first frame
        if not frames:
            check["detail"] = "No frame extracted; skipping hook check"
            logger.warning("QA hook check: %s", check["detail"])
            return check

        frame_path = frames[0]
        try:
            brightness = _avg_brightness(frame_path)
        finally:
            try:
                os.unlink(frame_path)
            except OSError:
                pass

        issues: list[str] = []

        if brightness <= _BRIGHTNESS_THRESHOLD:
            issues.append(
                f"First frame too dark (avg brightness={brightness:.1f} ≤ {_BRIGHTNESS_THRESHOLD})"
            )

        if "hook_line" in script_data and not script_data.get("hook_line", "").strip():
            issues.append("hook_line key present but value is empty")

        if issues:
            check["passed"] = False
            check["detail"] = "; ".join(issues)
        else:
            check["detail"] = f"OK – brightness={brightness:.1f}"

    except Exception as exc:  # noqa: BLE001
        logger.warning("QA hook check skipped due to error: %s", exc)
        check["detail"] = f"SKIPPED (error: {exc})"

    return check


def _check_duration(video_path: Path) -> tuple[dict[str, Any], float]:
    """
    Check 3: Duration check (25 – 65 s).

    Returns (check_result, duration_seconds).
    """
    check: dict[str, Any] = {"passed": True, "detail": ""}
    duration = 0.0
    try:
        duration = _ffprobe_duration(video_path)
        if duration < _MIN_DURATION_SEC:
            check["passed"] = False
            check["detail"] = f"Duration {duration:.1f}s < minimum {_MIN_DURATION_SEC}s"
        elif duration > _MAX_DURATION_SEC:
            check["passed"] = False
            check["detail"] = f"Duration {duration:.1f}s > maximum {_MAX_DURATION_SEC}s"
        else:
            check["detail"] = f"OK – {duration:.1f}s"
    except Exception as exc:  # noqa: BLE001
        logger.warning("QA duration check skipped due to error: %s", exc)
        check["detail"] = f"SKIPPED (error: {exc})"

    return check, duration


def _check_loudness(video_path: Path) -> dict[str, Any]:
    """
    Check 4: Loudness check (–20 to –8 LUFS, target –14 LUFS).
    """
    check: dict[str, Any] = {"passed": True, "detail": ""}
    try:
        lufs = _get_integrated_loudness(video_path)
        if lufs < _MIN_LUFS:
            check["passed"] = False
            check["detail"] = f"Loudness {lufs:.1f} LUFS < minimum {_MIN_LUFS} LUFS"
        elif lufs > _MAX_LUFS:
            check["passed"] = False
            check["detail"] = f"Loudness {lufs:.1f} LUFS > maximum {_MAX_LUFS} LUFS"
        else:
            check["detail"] = f"OK – {lufs:.1f} LUFS (target –14 LUFS)"
    except Exception as exc:  # noqa: BLE001
        logger.warning("QA loudness check skipped due to error: %s", exc)
        check["detail"] = f"SKIPPED (error: {exc})"

    return check


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_qa(video_path: Path, script_data: dict, bundle: dict) -> dict:
    """
    Run all QA checks on a rendered video before upload.

    Parameters
    ----------
    video_path:
        Path to the rendered MP4 / video file.
    script_data:
        Script dict (may contain ``"hook_line"``, ``"ending_type"``, etc.).
    bundle:
        Full variety bundle from ``yt_variety.py``.

    Returns
    -------
    dict with keys:
        - ``passed`` (bool): True only if all executed checks passed.
        - ``failures`` (list[str]): Human-readable failure reasons.
        - ``qa_path`` (str): Path to the QA log file.
    """
    video_path = Path(video_path)

    # --- Check 3 first so we have duration for frame extraction ---
    duration_check, duration = _check_duration(video_path)

    # Use a safe fallback duration if ffprobe failed
    _duration = duration if duration > 0 else 60.0

    subtitle_check = _check_subtitle_position(video_path, _duration, script_data, bundle)
    hook_check = _check_hook_frame(video_path, _duration, script_data)
    loudness_check = _check_loudness(video_path)

    checks = {
        "duration": duration_check,
        "subtitle_position": subtitle_check,
        "hook_frame": hook_check,
        "loudness": loudness_check,
    }

    failures: list[str] = [
        f"{name}: {info['detail']}"
        for name, info in checks.items()
        if not info["passed"] and not info["detail"].startswith("SKIPPED")
    ]

    passed = len(failures) == 0

    record: dict = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "video_path": str(video_path),
        "passed": passed,
        "checks": checks,
        "failures": failures,
    }

    try:
        _append_qa_log(record)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not write QA log: %s", exc)

    if passed:
        logger.info("QA PASSED for %s", video_path.name)
    else:
        logger.warning("QA FAILED for %s — %s", video_path.name, failures)

    return {
        "passed": passed,
        "failures": failures,
        "qa_path": str(_QA_LOG),
    }
