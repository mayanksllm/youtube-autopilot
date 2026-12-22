"""
motion_clips.py - Real moving footage for every scene (replaces static images).

Each scene is built from 1-3 short sub-clips (a cut every ~2.5-3.5s) so the
Short feels fast and alive instead of one still image with a slow zoom.

Source cascade per sub-clip:
  Tier 1: Pexels Video API   (PEXELS_API_KEY)   - free, portrait stock footage
  Tier 2: Pixabay Video API  (PIXABAY_API_KEY)  - free, optional
  Tier 3: AI/stock image + strong motion (zoom + pan + handheld drift)
          so the emergency fallback still moves.

Public entry point: build_scene_video(...)
"""

import os
import re
import random
import subprocess
import urllib.parse
from pathlib import Path
from typing import Callable, List, Optional, Set

import requests

try:
    from autopilot_config import VIDEO_FPS
except Exception:
    VIDEO_FPS = max(30, min(60, int(os.environ.get("VIDEO_FPS", "60") or 60)))

PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY", "")
PIXABAY_API_KEY = os.environ.get("PIXABAY_API_KEY", "")

W, H, FPS = 1080, 1920, VIDEO_FPS
TARGET_SUBCLIP_SECONDS = 1.6   # fast visual cut pace for Shorts retention
MIN_SUBCLIP_SECONDS = 1.0

_BANNED_FILLER_TERMS = {"office meeting", "corporate", "business", "paperwork", "typing keyboard"}

_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}


# -----------------------------------------------------------------------------
# Stock video search + download
# -----------------------------------------------------------------------------

def _pick_pexels_file(video: dict) -> Optional[dict]:
    """Choose a sharp 1080p-tier portrait mp4 first (prefer >=48fps when targeting 60fps)."""
    files = [f for f in video.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("link")]
    if not files:
        return None
    # Prefer true vertical HD clips (>=720px wide, >=1280px tall) so 9:16 isn't blurry upscale
    portrait_hd = [
        f for f in files
        if (f.get("height") or 0) >= (f.get("width") or 0)
        and (f.get("width") or 0) >= 720
        and (f.get("height") or 0) >= 1280
        and (f.get("height") or 0) <= 2600
    ]
    # Otherwise prefer >=1080p landscape so center-cropping to 9:16 still retains sharp detail
    full_hd = [f for f in files if (f.get("height") or 0) >= 1080 and (f.get("width") or 0) <= 2560]
    pool = portrait_hd or full_hd or [f for f in files if (f.get("height") or 0) >= 720] or files
    pool.sort(key=lambda f: (
        0 if (FPS >= 48 and (f.get("fps") or 0) >= 48) else 1,
        abs((f.get("width") or 1080) - 1080),
        (f.get("height") or 0) * (f.get("width") or 0),
    ))
    return pool[0]


def _search_pexels(query: str) -> List[dict]:
    if not PEXELS_API_KEY:
        return []
    out = []
    seen_ids = set()
    for orientation in ("portrait", None):
        try:
            params = {"query": query, "size": "medium", "per_page": 15}
            if orientation:
                params["orientation"] = orientation
            r = requests.get(
                "https://api.pexels.com/videos/search",
                params=params,
                headers={"Authorization": PEXELS_API_KEY},
                timeout=15,
            )
            if r.status_code != 200:
                continue
            for v in r.json().get("videos", []):
                vid_id = f"pexels_{v['id']}"
                if vid_id in seen_ids:
                    continue
                f = _pick_pexels_file(v)
                if f and (v.get("duration") or 0) >= 2:
                    seen_ids.add(vid_id)
                    out.append({"id": vid_id, "url": f["link"], "duration": float(v.get("duration") or 0)})
            if len(out) >= 3:
                break
        except Exception as e:
            print(f"   [Pexels Video Notice] {e}")
    return out


def _search_pixabay(query: str) -> List[dict]:
    if not PIXABAY_API_KEY:
        return []
    try:
        r = requests.get(
            "https://pixabay.com/api/videos/",
            params={"key": PIXABAY_API_KEY, "q": query, "per_page": 15, "safesearch": "true"},
            timeout=15,
        )
        if r.status_code != 200:
            return []
        out = []
        for h in r.json().get("hits", []):
            vids = h.get("videos", {})
            pick = vids.get("large") or vids.get("medium") or vids.get("small")
            if pick and pick.get("url") and (h.get("duration") or 0) >= 2:
                # Prefer portrait-ish sources; landscape gets center-cropped by the scale/crop filter
                out.append({"id": f"pixabay_{h['id']}", "url": pick["url"], "duration": float(h.get("duration") or 0),
                            "portrait": (pick.get("height") or 0) >= (pick.get("width") or 0)})
        out.sort(key=lambda x: not x.get("portrait", False))
        return out
    except Exception as e:
        print(f"   [Pixabay Video Notice] {e}")
        return []


def _download(url: str, dest: Path) -> bool:
    if dest.exists() and dest.stat().st_size > 50_000:
        return True
    try:
        with requests.get(url, headers=_UA, stream=True, timeout=40) as r:
            if r.status_code != 200:
                return False
            with open(dest, "wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 16):
                    f.write(chunk)
        return dest.stat().st_size > 50_000
    except Exception as e:
        print(f"   [Clip Download Notice] {e}")
        try:
            dest.unlink(missing_ok=True)
        except Exception:
            pass
        return False


def fetch_stock_clip(queries: List[str], cache_dir: Path, used_ids: Set[str], need_seconds: float) -> Optional[dict]:
    """Return {'path': Path, 'duration': float, 'id': str} for the first usable, unused clip."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    for q in queries:
        q = (q or "").strip()
        if not q:
            continue
        for search in (_search_pexels, _search_pixabay):
            results = [c for c in search(q) if c["id"] not in used_ids]
            if not results:
                continue
            # Prefer clips long enough for the cut, but shuffle the top picks for variety
            long_enough = [c for c in results if c["duration"] >= need_seconds]
            pool = (long_enough or results)[:6]
            random.shuffle(pool)
            for c in pool:
                dest = cache_dir / f"{c['id']}.mp4"
                if _download(c["url"], dest):
                    used_ids.add(c["id"])
                    return {"path": dest, "duration": c["duration"], "id": c["id"]}
    return None


# -----------------------------------------------------------------------------
# FFmpeg helpers
# -----------------------------------------------------------------------------

def _run(cmd: List[str]) -> None:
    subprocess.run(cmd, capture_output=True, text=True, check=True)


def _encode_args() -> List[str]:
    return ["-an", "-c:v", "libx264", "-preset", "superfast", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS)]


def _video_subclip(ffmpeg: str, src: Path, src_dur: float, sub_dur: float, badge: Optional[Path], out: Path, variant: int = 0) -> None:
    """Cut a random window from a stock clip, fill 1080x1920, add varied camera energy, overlay caption."""
    max_start = max(0.0, src_dur - sub_dur - 0.15)
    start = random.uniform(0.0, max_start) if max_start > 0 else 0.0
    loop_args = ["-stream_loop", "-1"] if src_dur < sub_dur + 0.15 else []
    # Varied push-in / pull-out / drift at target FPS keeps cuts fluid and visually distinct
    frames = max(2, int(sub_dur * FPS))
    motion_modes = [
        f"zoompan=z='1+0.06*on/{frames}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS}",
        f"zoompan=z='max(1.0,1.06-0.06*on/{frames})':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS}",
        f"zoompan=z='1.06':d=1:x='(iw-iw/zoom)*on/{frames}':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS}",
    ]
    zp = motion_modes[variant % len(motion_modes)]
    ow, oh = int(W * 1.08), int(H * 1.08)
    vf = (
        f"[0:v]scale={ow}:{oh}:force_original_aspect_ratio=increase:flags=lanczos,crop={ow}:{oh},setsar=1,fps={FPS},"
        f"{zp}[bg]"
    )
    if badge is not None:
        filt = f"{vf};[bg][1:v]overlay=0:0:shortest=1[outv]"
        cmd = [ffmpeg, "-y", *loop_args, "-ss", f"{start:.3f}", "-t", f"{sub_dur:.3f}", "-i", str(src),
               "-loop", "1", "-i", str(badge), "-filter_complex", filt, "-map", "[outv]",
               "-t", f"{sub_dur:.3f}", *_encode_args(), str(out)]
    else:
        filt = f"{vf};[bg]null[outv]"
        cmd = [ffmpeg, "-y", *loop_args, "-ss", f"{start:.3f}", "-t", f"{sub_dur:.3f}", "-i", str(src),
               "-filter_complex", filt, "-map", "[outv]", "-t", f"{sub_dur:.3f}", *_encode_args(), str(out)]
    _run(cmd)


def _image_motion_subclip(ffmpeg: str, img: Path, sub_dur: float, badge: Optional[Path], out: Path, variant: int) -> None:
    """Fallback: still image with real camera motion (zoom + pan + drift), not a bare slow zoom."""
    frames = max(2, int(sub_dur * FPS))
    moves = [
        # zoom in toward center
        ("min(1.0+0.22*on/{f},1.22)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),
        # pan left -> right while zoomed
        ("1.18", "(iw-iw/zoom)*on/{f}", "ih/2-(ih/zoom/2)+8*sin(on/9)"),
        # zoom out reveal
        ("max(1.22-0.22*on/{f},1.0)", "iw/2-(iw/zoom/2)+10*sin(on/11)", "ih/2-(ih/zoom/2)"),
        # slow rise (pedestal)
        ("1.16", "iw/2-(iw/zoom/2)", "(ih-ih/zoom)*(1-on/{f})"),
    ]
    z, x, y = moves[variant % len(moves)]
    z, x, y = z.format(f=frames), x.format(f=frames), y.format(f=frames)
    pre = f"scale={int(W*1.5)}:{int(H*1.5)}:force_original_aspect_ratio=increase,crop={int(W*1.5)}:{int(H*1.5)}"
    vf = f"[0:v]{pre},zoompan=z='{z}':d={frames}:x='{x}':y='{y}':s={W}x{H}:fps={FPS},setsar=1[bg]"
    if badge is not None:
        filt = f"{vf};[bg][1:v]overlay=0:0:shortest=1[outv]"
        cmd = [ffmpeg, "-y", "-loop", "1", "-i", str(img), "-loop", "1", "-i", str(badge),
               "-filter_complex", filt, "-map", "[outv]", "-t", f"{sub_dur:.3f}", *_encode_args(), str(out)]
    else:
        filt = f"{vf};[bg]null[outv]"
        cmd = [ffmpeg, "-y", "-loop", "1", "-i", str(img), "-filter_complex", filt, "-map", "[outv]",
               "-t", f"{sub_dur:.3f}", *_encode_args(), str(out)]
    _run(cmd)


def _concat(ffmpeg: str, parts: List[Path], out: Path, work_dir: Path) -> None:
    if len(parts) == 1:
        out.write_bytes(parts[0].read_bytes())
        return
    lst = work_dir / f"{out.stem}_concat.txt"
    with open(lst, "w", encoding="utf-8") as f:
        for p in parts:
            f.write(f"file '{p.resolve().as_posix()}'\n")
    _run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])


# -----------------------------------------------------------------------------
# Caption + query helpers
# -----------------------------------------------------------------------------

def split_caption_chunks(narration: str, n_chunks: int, max_words: int = 4) -> List[str]:
    """Split a scene's narration evenly into n caption chunks without dropping words."""
    words = narration.split()
    if not words:
        return [""] * n_chunks
    n_chunks = max(1, min(n_chunks, len(words)))
    base, rem = divmod(len(words), n_chunks)
    chunks = []
    pos = 0
    for i in range(n_chunks):
        step = base + (1 if i < rem else 0)
        chunks.append(" ".join(words[pos:pos + step]))
        pos += step
    return chunks


def key_word(chunk: str) -> str:
    words = re.findall(r"\w+", chunk, flags=re.UNICODE)
    return max(words, key=len) if words else ""


def query_variants(visual_query: str) -> List[str]:
    """'ancient stone temple pillars' -> full query, then 3-word and 2-word fallbacks."""
    vq = re.sub(r"[^\w\s-]", " ", visual_query or "").strip()
    if not vq:
        return []
    words = vq.split()
    variants = [" ".join(words[:4])]
    if len(words) > 3:
        variants.append(" ".join(words[:3]))
        variants.append(" ".join(words[-3:]))
    if len(words) > 2:
        variants.append(" ".join(words[:2]))
        variants.append(" ".join(words[-2:]))
    seen, out = set(), []
    for v in variants:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


# -----------------------------------------------------------------------------
# Public entry point
# -----------------------------------------------------------------------------

def build_scene_video(
    ffmpeg: str,
    scene_idx: int,
    dur: float,
    visual_query: str,
    image_prompt: str,
    badge_paths: List[Optional[Path]],
    out_path: Path,
    work_dir: Path,
    used_ids: Set[str],
    image_fn: Optional[Callable[[str, int], str]] = None,
    require_stock: bool = False,
    fallback_query: str = "",
) -> dict:
    """
    Build one scene (duration `dur`) out of len(badge_paths) moving sub-clips.
    badge_paths: one caption overlay per sub-clip (use None for no caption).
    Returns {'stock': n_stock_clips, 'image': n_image_fallbacks}.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = work_dir / "stock_cache"
    n_sub = len(badge_paths)
    sub_dur = dur / n_sub
    queries = [q for q in query_variants(visual_query) if q.lower() not in _BANNED_FILLER_TERMS]
    fb_queries = [q for q in query_variants(fallback_query) if q not in queries and q.lower() not in _BANNED_FILLER_TERMS]

    parts: List[Path] = []
    stats = {"stock": 0, "image": 0}
    fallback_img: Optional[Path] = None

    for i in range(n_sub):
        sub_out = work_dir / f"scene{scene_idx:02d}_sub{i}.mp4"
        badge = badge_paths[i]
        done = False

        if queries or fb_queries:
            # Rotate primary scene queries so cuts inside one scene are not identical footage,
            # then fall back to topic-level queries before resorting to images.
            ordered = (queries[i % len(queries):] + queries[:i % len(queries)]) if queries else []
            ordered.extend(fb_queries)
            clip = fetch_stock_clip(ordered, cache_dir, used_ids, need_seconds=sub_dur)
            if clip:
                try:
                    _video_subclip(ffmpeg, clip["path"], clip["duration"], sub_dur, badge, sub_out, variant=scene_idx + i)
                    stats["stock"] += 1
                    done = True
                except subprocess.CalledProcessError as e:
                    print(f"   [Stock Clip Render Notice] scene {scene_idx} sub {i}: {(e.stderr or '')[-160:]}")

        if not done:
            if require_stock and stats["stock"] == 0 and i == 0:
                raise RuntimeError(f"No stock video found for '{visual_query}'")
            if fallback_img is None and image_fn is not None:
                try:
                    fallback_img = Path(image_fn(image_prompt, scene_idx))
                except Exception as e:
                    print(f"   [Image Fallback Notice] {e}")
            if fallback_img is None:
                raise RuntimeError(f"No footage or image available for scene {scene_idx}")
            _image_motion_subclip(ffmpeg, fallback_img, sub_dur, badge, sub_out, variant=scene_idx + i)
            stats["image"] += 1

        parts.append(sub_out)

    _concat(ffmpeg, parts, out_path, work_dir)
    return stats

