"""
stats_collector.py
==================
Fetches YouTube video statistics and analytics for all videos uploaded in the
last 30 days and saves incremental snapshots to data/stats/<video_id>.json.

Env vars required:
  YOUTUBE_REFRESH_TOKEN   – OAuth2 refresh token
  CLIENT_SECRETS_JSON     – JSON string of the client_secrets.json file
                            (must have an "installed" or "web" key)

Daily quota budget: MAX_API_CALLS (default 100) across all videos.
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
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
log = logging.getLogger("stats_collector")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DATA_VIDEOS_DIR = Path("data/videos")
DATA_STATS_DIR = Path("data/stats")
MAX_API_CALLS = 100          # daily quota budget
RETRY_LIMIT = 2              # network retries before giving up
QUOTA_SLEEP_SECONDS = 60     # sleep when 403 quota hit
LOOKBACK_DAYS = 30           # only process videos from the last N days

# Snapshot label windows (hours after upload)
_LABEL_WINDOWS = [
    # (min_hours, max_hours, label)
    (0,    36,   "24h"),
    (48,   96,   "72h"),
    (144,  192,  "7d"),
]

# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

def _get_credentials(include_analytics: bool = True):
    """Return refreshed google.oauth2.credentials.Credentials from env vars or token.json."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from autopilot_config import restore_youtube_credentials, BASE_DIR

    restore_youtube_credentials(force=os.environ.get("GITHUB_ACTIONS") == "true")

    scopes = ["https://www.googleapis.com/auth/youtube.readonly"]
    if include_analytics:
        scopes.append("https://www.googleapis.com/auth/yt-analytics.readonly")

    token_file = BASE_DIR / "token.json"
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), scopes)
    else:
        cs_json = os.environ.get("CLIENT_SECRETS_JSON", "{}")
        cs = json.loads(cs_json) if cs_json.strip() else {}
        app = cs.get("installed") or cs.get("web") or {}
        creds = Credentials(
            token=None,
            refresh_token=os.environ.get("YOUTUBE_REFRESH_TOKEN", ""),
            token_uri="https://oauth2.googleapis.com/token",
            client_id=app.get("client_id", ""),
            client_secret=app.get("client_secret", ""),
            scopes=scopes,
        )

    if not creds.valid or creds.expired:
        creds.refresh(Request())
    return creds


def _build_services():
    """Return (youtube_v3_service, youtubeAnalytics_v2_service_or_None)."""
    from googleapiclient.discovery import build

    try:
        creds = _get_credentials(include_analytics=True)
        yt = build("youtube", "v3", credentials=creds)
        yta = build("youtubeAnalytics", "v2", credentials=creds)
        return yt, yta
    except Exception as exc:
        if "invalid_scope" in str(exc).lower():
            log.warning("yt-analytics.readonly scope not authorized on current token; falling back to youtube.readonly.")
            creds = _get_credentials(include_analytics=False)
            yt = build("youtube", "v3", credentials=creds)
            return yt, None
        raise


# ---------------------------------------------------------------------------
# Quota counter
# ---------------------------------------------------------------------------

class QuotaCounter:
    def __init__(self, limit: int):
        self._limit = limit
        self._used = 0

    def consume(self, units: int = 1) -> bool:
        """Return True if budget allows; False if exhausted."""
        if self._used + units > self._limit:
            log.warning("Daily quota budget exhausted (%d/%d calls used).", self._used, self._limit)
            return False
        self._used += units
        return True

    @property
    def remaining(self) -> int:
        return self._limit - self._used


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------

def _api_call_with_retry(fn, *args, quota: QuotaCounter, units: int = 1, **kwargs):
    """
    Execute *fn(*args, **kwargs)* with up to RETRY_LIMIT retries on network errors.
    Returns (result, error_code) where error_code is None on success, or one of
    'quota_exceeded', 'not_found', 'network_error', 'budget_exceeded'.
    """
    if not quota.consume(units):
        return None, "budget_exceeded"

    for attempt in range(1, RETRY_LIMIT + 2):  # 1 try + RETRY_LIMIT retries
        try:
            result = fn(*args, **kwargs).execute()
            return result, None
        except Exception as exc:
            exc_str = str(exc)
            # Check HTTP error codes
            status_code = getattr(getattr(exc, "resp", None), "status", None)
            if status_code is None:
                # Try to parse from googleapiclient HttpError
                import re
                m = re.search(r'"code":\s*(\d+)', exc_str)
                status_code = int(m.group(1)) if m else None

            if status_code == 403:
                low = exc_str.lower()
                if any(tok in low for tok in ("accessnotconfigured", "insufficientpermissions", "forbidden")):
                    log.warning("403 permission/API not enabled: %s", exc_str[:180])
                    return None, "access_denied"
                log.warning("403 quota error (attempt %d). Sleeping %ds.", attempt, QUOTA_SLEEP_SECONDS)
                time.sleep(QUOTA_SLEEP_SECONDS)
                return None, "quota_exceeded"
            elif status_code == 404:
                log.warning("404 not found — video likely deleted.")
                return None, "not_found"
            else:
                log.warning("API error (attempt %d/%d): %s", attempt, RETRY_LIMIT + 1, exc_str)
                if attempt <= RETRY_LIMIT:
                    time.sleep(2 ** attempt)
                else:
                    return None, "network_error"
    return None, "network_error"


# ---------------------------------------------------------------------------
# Snapshot label logic
# ---------------------------------------------------------------------------

def _snapshot_label(upload_time: datetime, existing_snapshots: list[dict]) -> str:
    """
    Determine the label for a new snapshot based on how much time has elapsed
    since upload and how many snapshots already exist.
    """
    n = len(existing_snapshots)
    now = datetime.now(timezone.utc)
    hours_since_upload = (now - upload_time).total_seconds() / 3600

    if n == 0:
        return "24h"

    for min_h, max_h, label in _LABEL_WINDOWS[1:]:  # skip 24h (n==0 handled above)
        if min_h <= hours_since_upload <= max_h:
            # Only assign label once
            already_has = any(s.get("snapshot_label") == label for s in existing_snapshots)
            if not already_has:
                return label

    return "latest"


# ---------------------------------------------------------------------------
# Stats fetching
# ---------------------------------------------------------------------------

def _fetch_data_api_stats(yt, video_id: str, quota: QuotaCounter) -> dict[str, Any] | None:
    """
    Fetch views, likes, comments from YouTube Data API v3 videos.list.
    Counts as 1 quota unit.
    """
    result, err = _api_call_with_retry(
        yt.videos().list,
        part="statistics",
        id=video_id,
        quota=quota,
        units=1,
    )
    if err == "access_denied":
        return {"_disable_analytics": True, "averageViewDuration": 0.0, "averageViewPercentage": 0.0}
    if err or not result:
        return None

    items = result.get("items", [])
    if not items:
        log.warning("No items returned for video_id=%s (possibly deleted).", video_id)
        return None

    stats = items[0].get("statistics", {})
    return {
        "views": int(stats.get("viewCount", 0)),
        "likes": int(stats.get("likeCount", 0)),
        "comments": int(stats.get("commentCount", 0)),
    }


_ANALYTICS_DISABLED = False


def _fetch_analytics_stats(yta, video_id: str, upload_time: datetime, quota: QuotaCounter) -> dict[str, Any] | None:
    """
    Fetch averageViewDuration and averageViewPercentage from YouTube Analytics API.
    Counts as 1 quota unit.
    """
    global _ANALYTICS_DISABLED
    if _ANALYTICS_DISABLED or yta is None:
        return {"averageViewDuration": 0.0, "averageViewPercentage": 0.0}

    start_date = upload_time.strftime("%Y-%m-%d")
    end_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    result, err = _api_call_with_retry(
        yta.reports().query,
        ids="channel==MINE",
        startDate=start_date,
        endDate=end_date,
        metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage",
        filters=f"video=={video_id}",
        quota=quota,
        units=1,
    )
    if err == "access_denied":
        _ANALYTICS_DISABLED = True
        log.warning("YouTube Analytics API disabled/unauthorized for this project; using Data API metrics only.")
        return {"averageViewDuration": 0.0, "averageViewPercentage": 0.0}
    if err or not result:
        return None

    rows = result.get("rows", [])
    if not rows:
        log.info("No analytics rows for video_id=%s yet.", video_id)
        return {"averageViewDuration": 0.0, "averageViewPercentage": 0.0}

    # columns: views, estimatedMinutesWatched, averageViewDuration, averageViewPercentage
    row = rows[0]
    return {
        "averageViewDuration": float(row[2]) if len(row) > 2 else 0.0,
        "averageViewPercentage": float(row[3]) if len(row) > 3 else 0.0,
    }


# ---------------------------------------------------------------------------
# Snapshot I/O
# ---------------------------------------------------------------------------

def _load_snapshots(video_id: str) -> dict:
    """Load existing snapshot file or return empty structure."""
    path = DATA_STATS_DIR / f"{video_id}.json"
    if path.exists():
        try:
            with path.open("r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("Could not read %s: %s. Starting fresh.", path, exc)
    return {"video_id": video_id, "snapshots": []}


def _save_snapshots(data: dict) -> None:
    """Persist snapshot data to disk."""
    DATA_STATS_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_STATS_DIR / f"{data['video_id']}.json"
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Video discovery
# ---------------------------------------------------------------------------

def _discover_recent_videos() -> list[dict]:
    """
    Scan data/videos/*.json and return video metadata for videos uploaded
    within the last LOOKBACK_DAYS days.
    """
    if not DATA_VIDEOS_DIR.exists():
        log.info("data/videos/ does not exist yet — nothing to process.")
        return []

    cutoff = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    recent: list[dict] = []

    for path in sorted(DATA_VIDEOS_DIR.glob("*.json")):
        try:
            with path.open("r", encoding="utf-8") as f:
                recipe = json.load(f)
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("Skipping %s: %s", path.name, exc)
            continue

        video_id = recipe.get("youtube_video_id") or recipe.get("video_id")
        upload_str = recipe.get("upload_time_utc")
        if not video_id or str(video_id).startswith(("dry_run_", "LOCAL", "SIM_")) or not upload_str:
            log.info("Skipping non-uploaded recipe %s.", path.name)
            continue

        try:
            upload_time = datetime.fromisoformat(upload_str.replace("Z", "+00:00"))
            if upload_time.tzinfo is None:
                upload_time = upload_time.replace(tzinfo=timezone.utc)
        except ValueError as exc:
            log.warning("Skipping %s: bad upload_time_utc — %s", path.name, exc)
            continue

        if upload_time >= cutoff:
            recent.append({"video_id": video_id, "upload_time": upload_time, "recipe": recipe})

    log.info("Found %d video(s) uploaded in the last %d days.", len(recent), LOOKBACK_DAYS)
    return recent


# ---------------------------------------------------------------------------
# Main logic
# ---------------------------------------------------------------------------

def process_video(yt, yta, video_id: str, upload_time: datetime, quota: QuotaCounter) -> bool:
    """
    Fetch stats for a single video, append a snapshot, and save.
    Returns True on success, False on skip.
    """
    if quota.remaining < 2:
        log.warning("Insufficient quota for video_id=%s (need 2, have %d). Skipping.", video_id, quota.remaining)
        return False

    log.info("Processing video_id=%s (quota remaining: %d).", video_id, quota.remaining)

    # Fetch Data API stats
    data_stats = _fetch_data_api_stats(yt, video_id, quota)
    if data_stats is None:
        log.warning("Skipping video_id=%s due to Data API error.", video_id)
        return False

    # Fetch Analytics API stats (optional when yt-analytics.readonly / Analytics API isn't enabled)
    if yta is not None:
        analytics = _fetch_analytics_stats(yta, video_id, upload_time, quota)
        if analytics is None:
            log.warning("Analytics fetch failed for video_id=%s; using zeros.", video_id)
            analytics = {"averageViewDuration": 0.0, "averageViewPercentage": 0.0}
    else:
        analytics = {"averageViewDuration": 0.0, "averageViewPercentage": 0.0}

    # Build snapshot
    snapshot_data = _load_snapshots(video_id)
    label = _snapshot_label(upload_time, snapshot_data["snapshots"])

    snapshot = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "snapshot_label": label,
        "views": data_stats["views"],
        "likes": data_stats["likes"],
        "comments": data_stats["comments"],
        "averageViewDuration": analytics["averageViewDuration"],
        "averageViewPercentage": analytics["averageViewPercentage"],
    }
    snapshot_data["snapshots"].append(snapshot)
    _save_snapshots(snapshot_data)
    log.info(
        "Saved snapshot '%s' for video_id=%s (views=%d, avgViewPct=%.1f%%).",
        label, video_id, snapshot["views"], snapshot["averageViewPercentage"],
    )
    return True


def main() -> None:
    log.info("=== stats_collector starting ===")
    DATA_STATS_DIR.mkdir(parents=True, exist_ok=True)

    videos = _discover_recent_videos()
    if not videos:
        log.info("No recent videos found. Exiting.")
        return

    quota = QuotaCounter(MAX_API_CALLS)

    try:
        yt, yta = _build_services()
    except Exception as exc:
        log.error("Failed to build YouTube services: %s", exc)
        return

    success_count = 0
    skip_count = 0

    for entry in videos:
        if quota.remaining < 2:
            log.warning("Quota budget nearly exhausted. Stopping early.")
            break
        ok = process_video(yt, yta, entry["video_id"], entry["upload_time"], quota)
        if ok:
            success_count += 1
        else:
            skip_count += 1

    log.info(
        "=== stats_collector done: %d processed, %d skipped, %d API calls used ===",
        success_count, skip_count, MAX_API_CALLS - quota.remaining,
    )


if __name__ == "__main__":
    main()
