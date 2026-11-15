"""
analyzer.py
===========
Reads all video recipe files (data/videos/*.json) and stats snapshot files
(data/stats/*.json), joins them on video_id, and produces:

  - data/strategy.json  – weighted field options + exploration config
  - reports/weekly.md   – human-readable performance report

Auto-revert: if the last 10 videos are >10% worse than the previous 10 by
avg_averageViewPercentage, a note is appended to data/changes.md and
current_experiment_field is reset to null in strategy.json.
"""

from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%SZ",
)
log = logging.getLogger("analyzer")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
DATA_VIDEOS_DIR = Path("data/videos")
DATA_STATS_DIR = Path("data/stats")
STRATEGY_PATH = Path("data/strategy.json")
CHANGES_PATH = Path("data/changes.md")
WEEKLY_REPORT_PATH = Path("reports/weekly.md")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
MIN_SAMPLE_SIZE = 10
EXPLORATION_RATE = 0.20
AUTO_REVERT_THRESHOLD = 0.10   # 10% worse triggers revert
WINDOW_SIZE = 10               # number of videos for revert comparison

# Fields to analyze (dot-notation for nested keys)
ANALYSIS_FIELDS = [
    "hook_type",
    "length_bracket",
    "visual_style",
    "voice",
    "ending_type",
    "subtitle_style.color_palette",
]


def _derive_length_bracket(script_length_sec: float) -> str:
    """Bin script length into analytical buckets."""
    sec = float(script_length_sec or 0)
    if sec < 35:
        return "30-35s"
    elif sec <= 40:
        return "35-40s"
    else:
        return "40-45s"


# ---------------------------------------------------------------------------
# Data loading helpers
# ---------------------------------------------------------------------------

def _load_json(path: Path) -> dict | None:
    """Load a JSON file, returning None on error."""
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("Could not load %s: %s", path, exc)
        return None


def _load_all_recipes() -> dict[str, dict]:
    """Return {video_id: recipe} for all files in data/videos/."""
    recipes: dict[str, dict] = {}
    if not DATA_VIDEOS_DIR.exists():
        log.info("data/videos/ does not exist — no recipes to load.")
        return recipes
    for path in sorted(DATA_VIDEOS_DIR.glob("*.json")):
        data = _load_json(path)
        if data and "video_id" in data:
            recipes[data["video_id"]] = data
    log.info("Loaded %d recipe(s).", len(recipes))
    return recipes


def _load_all_stats() -> dict[str, dict]:
    """Return {video_id: stats_data} for all files in data/stats/."""
    stats: dict[str, dict] = {}
    if not DATA_STATS_DIR.exists():
        log.info("data/stats/ does not exist — no stats to load.")
        return stats
    for path in sorted(DATA_STATS_DIR.glob("*.json")):
        data = _load_json(path)
        if data and "video_id" in data:
            stats[data["video_id"]] = data
    log.info("Loaded stats for %d video(s).", len(stats))
    return stats


# ---------------------------------------------------------------------------
# Metric extraction
# ---------------------------------------------------------------------------

def _best_snapshot_metrics(stats_data: dict) -> dict[str, float] | None:
    """
    Return the metrics from the most recent snapshot for a video.
    Returns None if no snapshots exist.
    """
    snapshots = stats_data.get("snapshots", [])
    if not snapshots:
        return None
    # Use the latest snapshot (last in list)
    snap = snapshots[-1]
    return {
        "views": float(snap.get("views", 0)),
        "likes": float(snap.get("likes", 0)),
        "comments": float(snap.get("comments", 0)),
        "averageViewDuration": float(snap.get("averageViewDuration", 0.0)),
        "averageViewPercentage": float(snap.get("averageViewPercentage", 0.0)),
    }


def _get_nested(d: dict, dotted_key: str) -> Any:
    """Retrieve a value using dot-notation key (e.g., 'subtitle_style.color_palette')."""
    parts = dotted_key.split(".")
    cur = d
    for part in parts:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


# ---------------------------------------------------------------------------
# Joined dataset
# ---------------------------------------------------------------------------

def _build_joined_dataset(recipes: dict[str, dict], stats: dict[str, dict]) -> list[dict]:
    """
    Join recipes and stats on video_id.
    Returns list of dicts with keys: video_id, upload_time_utc, metrics, recipe.
    """
    joined = []
    for video_id, recipe in recipes.items():
        if video_id not in stats:
            continue  # no stats yet
        metrics = _best_snapshot_metrics(stats[video_id])
        if metrics is None:
            continue
        rec = dict(recipe)
        rec["length_bracket"] = _derive_length_bracket(rec.get("script_length_sec", 0))
        joined.append(
            {
                "video_id": video_id,
                "upload_time_utc": rec.get("upload_time_utc", ""),
                "metrics": metrics,
                "recipe": rec,
            }
        )
    log.info("Joined dataset contains %d video(s) with both recipe and stats.", len(joined))
    return joined


# ---------------------------------------------------------------------------
# Softmax weight computation
# ---------------------------------------------------------------------------

def _softmax(scores: list[float]) -> list[float]:
    """Compute softmax probabilities over a list of scores."""
    if not scores:
        return []
    max_s = max(scores)
    exps = [math.exp(s - max_s) for s in scores]
    total = sum(exps)
    return [e / total for e in exps]


def _compute_field_weights(dataset: list[dict], field: str) -> dict:
    """
    Group videos by field value, compute avg metrics, rank, and assign softmax weights.
    Returns the field_weights entry dict.
    """
    # Group
    groups: dict[str, list[float]] = {}  # option_value -> [avg_view_pct, ...]
    group_views: dict[str, list[float]] = {}

    for entry in dataset:
        value = _get_nested(entry["recipe"], field)
        if value is None:
            continue
        # Normalize to string key
        key = str(value).strip()
        groups.setdefault(key, []).append(entry["metrics"]["averageViewPercentage"])
        group_views.setdefault(key, []).append(entry["metrics"]["views"])

    # Filter groups with enough data
    eligible = {k: v for k, v in groups.items() if len(v) >= MIN_SAMPLE_SIZE}
    has_enough_data = len(eligible) >= 2  # need at least 2 options to compare

    if not eligible:
        return {"has_enough_data": False, "options": {}}

    # Compute averages
    option_stats: list[tuple[str, float, float, int]] = []  # (key, avg_pct, avg_views, count)
    for key, pcts in eligible.items():
        avg_pct = sum(pcts) / len(pcts)
        avg_v = sum(group_views[key]) / len(group_views[key])
        option_stats.append((key, avg_pct, avg_v, len(pcts)))

    # Sort by avg_pct desc, then avg_views desc
    option_stats.sort(key=lambda x: (x[1], x[2]), reverse=True)

    # Softmax weights over avg_pct
    scores = [s[1] for s in option_stats]
    weights = _softmax(scores)

    # Reserve EXPLORATION_RATE for exploration (scale down proportionally)
    exploit_total = 1.0 - EXPLORATION_RATE
    final_weights = [w * exploit_total for w in weights]

    options: dict[str, dict] = {}
    for i, (key, avg_pct, avg_v, count) in enumerate(option_stats):
        options[key] = {
            "weight": round(final_weights[i], 4),
            "avg_view_pct": round(avg_pct, 2),
            "avg_views": round(avg_v, 1),
            "count": count,
        }

    return {"has_enough_data": has_enough_data, "options": options}


# ---------------------------------------------------------------------------
# Auto-revert logic
# ---------------------------------------------------------------------------

def _check_auto_revert(dataset: list[dict]) -> tuple[bool, float, float]:
    """
    Compare last WINDOW_SIZE videos vs previous WINDOW_SIZE by avg_averageViewPercentage.
    Returns (should_revert, last_avg, prev_avg).
    """
    if len(dataset) < WINDOW_SIZE * 2:
        return False, 0.0, 0.0

    # Sort by upload_time_utc ascending
    sorted_ds = sorted(dataset, key=lambda x: x.get("upload_time_utc", ""))
    prev_window = sorted_ds[-(WINDOW_SIZE * 2) : -WINDOW_SIZE]
    last_window = sorted_ds[-WINDOW_SIZE:]

    def avg_pct(window: list[dict]) -> float:
        vals = [e["metrics"]["averageViewPercentage"] for e in window]
        return sum(vals) / len(vals) if vals else 0.0

    prev_avg = avg_pct(prev_window)
    last_avg = avg_pct(last_window)

    if prev_avg == 0:
        return False, last_avg, prev_avg

    drop = (prev_avg - last_avg) / prev_avg
    should_revert = drop > AUTO_REVERT_THRESHOLD
    return should_revert, last_avg, prev_avg


def _load_strategy() -> dict:
    """Load existing strategy.json or return defaults."""
    if STRATEGY_PATH.exists():
        data = _load_json(STRATEGY_PATH)
        if data:
            return data
    return {
        "last_updated": "",
        "min_sample_size": MIN_SAMPLE_SIZE,
        "field_weights": {},
        "exploration_rate": EXPLORATION_RATE,
        "experiment_cycle": 1,
        "current_experiment_field": None,
    }


def _append_changes_note(msg: str) -> None:
    """Append a timestamped note to data/changes.md."""
    CHANGES_PATH.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).isoformat()
    with CHANGES_PATH.open("a", encoding="utf-8") as f:
        f.write(f"\n## {ts}\n\n{msg}\n")
    log.info("Appended note to %s.", CHANGES_PATH)


# ---------------------------------------------------------------------------
# Report generation
# ---------------------------------------------------------------------------

def _generate_weekly_report(strategy: dict, dataset: list[dict]) -> str:
    """Generate a Markdown weekly report string."""
    ts = strategy.get("last_updated", "unknown")
    total_videos = len(dataset)

    lines = [
        "# YouTube Shorts Weekly Performance Report",
        "",
        f"**Generated:** {ts}  ",
        f"**Total Videos Analysed:** {total_videos}  ",
        f"**Min Sample Size for Comparison:** {MIN_SAMPLE_SIZE}  ",
        "",
        "---",
        "",
    ]

    field_weights = strategy.get("field_weights", {})
    if not field_weights:
        lines.append("_Not enough data yet to generate field comparisons._")
    else:
        for field, fw in field_weights.items():
            lines.append(f"## Field: `{field}`")
            has_enough = fw.get("has_enough_data", False)
            options = fw.get("options", {})
            if not has_enough or not options:
                lines.append(f"_Insufficient data (need {MIN_SAMPLE_SIZE}+ videos per option)._")
                lines.append("")
                continue

            lines.append("")
            lines.append("| Option | Weight | Avg View % | Avg Views | Count |")
            lines.append("|--------|--------|------------|-----------|-------|")
            for opt, stats in options.items():
                lines.append(
                    f"| {opt} "
                    f"| {stats['weight']:.4f} "
                    f"| {stats['avg_view_pct']:.1f}% "
                    f"| {stats['avg_views']:.0f} "
                    f"| {stats['count']} |"
                )
            lines.append("")

            # Top performer
            best_opt = next(iter(options))  # already sorted desc
            best = options[best_opt]
            lines.append(
                f"> **Top performer:** `{best_opt}` — "
                f"{best['avg_view_pct']:.1f}% avg view percentage, "
                f"{best['avg_views']:.0f} avg views across {best['count']} videos."
            )
            lines.append("")

    # Auto-revert status
    lines.append("---")
    lines.append("")
    lines.append("## Recommended Strategy")
    lines.append("")
    exp_field = strategy.get("current_experiment_field")
    exp_cycle = strategy.get("experiment_cycle", 1)
    exp_rate = strategy.get("exploration_rate", EXPLORATION_RATE)
    lines.append(f"- **Exploration rate:** {exp_rate * 100:.0f}%")
    lines.append(f"- **Experiment cycle:** {exp_cycle}")
    lines.append(
        f"- **Current experiment field:** {exp_field if exp_field else '_None (stable mode)_'}"
    )
    lines.append("")

    # Top 5 videos overall
    if dataset:
        sorted_ds = sorted(
            dataset,
            key=lambda x: (x["metrics"]["averageViewPercentage"], x["metrics"]["views"]),
            reverse=True,
        )
        lines.append("## Top 5 Videos by Avg View %")
        lines.append("")
        lines.append("| # | Video ID | Avg View % | Views |")
        lines.append("|---|----------|------------|-------|")
        for i, entry in enumerate(sorted_ds[:5], 1):
            vid = entry["video_id"]
            pct = entry["metrics"]["averageViewPercentage"]
            v = entry["metrics"]["views"]
            lines.append(f"| {i} | {vid} | {pct:.1f}% | {v:.0f} |")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    log.info("=== analyzer starting ===")

    # Ensure output dirs exist
    Path("data").mkdir(parents=True, exist_ok=True)
    Path("reports").mkdir(parents=True, exist_ok=True)

    # Load data
    recipes = _load_all_recipes()
    stats = _load_all_stats()

    if not recipes:
        log.info("No recipe files found. Exiting.")
        return

    dataset = _build_joined_dataset(recipes, stats)

    # Load or init strategy
    strategy = _load_strategy()

    # Compute field weights
    field_weights: dict[str, dict] = {}
    for field in ANALYSIS_FIELDS:
        log.info("Computing weights for field: %s", field)
        fw = _compute_field_weights(dataset, field)
        field_weights[field] = fw

    strategy["field_weights"] = field_weights
    strategy["last_updated"] = datetime.now(timezone.utc).isoformat()
    strategy["min_sample_size"] = MIN_SAMPLE_SIZE
    strategy["exploration_rate"] = EXPLORATION_RATE

    # Auto-revert check
    should_revert, last_avg, prev_avg = _check_auto_revert(dataset)
    if should_revert:
        pct_drop = (prev_avg - last_avg) / prev_avg * 100
        note = (
            f"**Auto-revert triggered.**\n\n"
            f"Last {WINDOW_SIZE} videos avg view%: {last_avg:.2f}%\n"
            f"Previous {WINDOW_SIZE} videos avg view%: {prev_avg:.2f}%\n"
            f"Drop: {pct_drop:.1f}% (threshold: {AUTO_REVERT_THRESHOLD * 100:.0f}%)\n\n"
            f"`current_experiment_field` has been reset to null."
        )
        _append_changes_note(note)
        strategy["current_experiment_field"] = None
        log.warning(
            "Auto-revert: last %d avg=%.2f%% vs prev %d avg=%.2f%% → resetting experiment field.",
            WINDOW_SIZE, last_avg, WINDOW_SIZE, prev_avg,
        )

    # Save strategy.json
    STRATEGY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with STRATEGY_PATH.open("w", encoding="utf-8") as f:
        json.dump(strategy, f, indent=2, ensure_ascii=False)
    log.info("Saved %s.", STRATEGY_PATH)

    # Generate and save weekly report
    report_md = _generate_weekly_report(strategy, dataset)
    WEEKLY_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with WEEKLY_REPORT_PATH.open("w", encoding="utf-8") as f:
        f.write(report_md)
    log.info("Saved %s.", WEEKLY_REPORT_PATH)

    log.info("=== analyzer done ===")


if __name__ == "__main__":
    main()
