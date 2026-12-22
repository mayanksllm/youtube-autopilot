"""
subtitle_styles.py - 4 approved subtitle palettes for YouTube Shorts.
Used by the RemotionVideoAssembler caption renderer.
"""

import random
import re
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# Palette definitions
# ---------------------------------------------------------------------------
PALETTES = {
    "white_yellow": {
        "id": "white_yellow",
        "name": "White/Yellow High-Contrast",
        "font_color": (255, 255, 255),
        "highlight_color": (255, 255, 0),
        "stroke_color": (0, 0, 0),
        "stroke_width": 5,
        "highlight_mode": "word_by_word",
    },
    "white_green": {
        "id": "white_green",
        "name": "White/Green Energy",
        "font_color": (255, 255, 255),
        "highlight_color": (0, 255, 100),
        "stroke_color": (0, 0, 0),
        "stroke_width": 5,
        "highlight_mode": "word_by_word",
    },
    "yellow_white": {
        "id": "yellow_white",
        "name": "Yellow/White Neon",
        "font_color": (255, 255, 0),
        "highlight_color": (255, 255, 255),
        "stroke_color": (0, 0, 0),
        "stroke_width": 5,
        "highlight_mode": "word_by_word",
    },
    "white_cyan": {
        "id": "white_cyan",
        "name": "White/Cyan Neon",
        "font_color": (255, 255, 255),
        "highlight_color": (0, 255, 255),
        "stroke_color": (0, 0, 0),
        "stroke_width": 5,
        "highlight_mode": "word_by_word",
    },
}

PALETTE_LIST = list(PALETTES.values())

# Common font search paths (Windows + Linux fallbacks)
_FONT_CANDIDATES = [
    # Windows
    Path("C:/Windows/Fonts/Impact.ttf"),
    Path("C:/Windows/Fonts/arialbd.ttf"),
    Path("C:/Windows/Fonts/arial.ttf"),
    # Linux / macOS
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    Path("/Library/Fonts/Arial Bold.ttf"),
    Path("/System/Library/Fonts/Helvetica.ttc"),
]


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def get_palette(palette_id: str) -> dict:
    """Return palette by id, default to white_yellow."""
    return PALETTES.get(palette_id, PALETTES["white_yellow"])


_COMMON_CAP_WORDS = {
    "aur", "lekin", "par", "magar", "jab", "tab", "kya", "kyun", "kaise", "yeh", "ye",
    "woh", "wo", "ek", "is", "us", "in", "un", "agar", "toh", "phir", "ab", "aaj",
    "the", "this", "that", "when", "what", "why", "how", "but", "and", "or", "in", "on",
    "a", "an", "for", "with", "from", "into", "sabse", "duniya", "hum", "aap", "sirf",
}


def is_number_or_name(word: str, is_first_word: bool = False) -> bool:
    """Return True if word is a number or genuine mid-sentence proper noun/acronym."""
    cleaned = re.sub(r"[^\w]", "", word)
    if not cleaned:
        return False
    if re.match(r"^\d+", cleaned):
        return True
    if cleaned.lower() in _COMMON_CAP_WORDS:
        return False
    # Acronyms (e.g. NASA, UV, DNA) only when input isn't an all-caps sentence
    if len(cleaned) >= 2 and cleaned.isupper() and not is_first_word:
        return True
    return (not is_first_word) and len(cleaned) > 2 and cleaned[0].isupper() and not cleaned.isupper()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _load_font(size: int) -> ImageFont.FreeTypeFont:
    """Try to load a TrueType font at the given size; fall back to default."""
    for candidate in _FONT_CANDIDATES:
        if candidate.exists():
            try:
                return ImageFont.truetype(str(candidate), size)
            except OSError:
                continue
    # Pillow built-in bitmap fallback (no size control)
    return ImageFont.load_default()


def _wrap_text(text: str, max_chars: int, max_lines: int) -> list[list[str]]:
    """
    Split *text* into at most *max_lines* balanced lines without dropping words.
    """
    words = text.split()
    if not words:
        return []
    if max_lines <= 1 or len(" ".join(words)) <= max_chars or len(words) == 1:
        return [words]

    # Try balanced 2-line split first when max_lines == 2 so captions never drop words
    if max_lines == 2:
        total_chars = len(" ".join(words))
        target = total_chars / 2.0
        best_idx = 1
        best_diff = float("inf")
        running = 0
        for idx in range(1, len(words)):
            running += len(words[idx - 1]) + (1 if idx > 1 else 0)
            diff = abs(running - target)
            if diff < best_diff:
                best_diff = diff
                best_idx = idx
        return [words[:best_idx], words[best_idx:]]

    lines: list[list[str]] = []
    current_line: list[str] = []
    current_len = 0

    for word in words:
        word_len = len(word)
        needed = current_len + word_len + (1 if current_line else 0)
        if needed <= max_chars or not current_line or len(lines) + 1 >= max_lines:
            current_line.append(word)
            current_len = needed
        else:
            lines.append(current_line)
            current_line = [word]
            current_len = word_len

    if current_line:
        lines.append(current_line)

    return lines


def _draw_word_with_stroke(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    word: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple,
    stroke_color: tuple,
    stroke_width: int,
) -> None:
    """Draw *word* at (x, y) with soft drop shadow and thick black outline."""
    shadow_col = (0, 0, 0, 185)
    draw.text((x + 4, y + 6), word, font=font, fill=shadow_col)
    offsets = range(-stroke_width, stroke_width + 1, max(1, stroke_width // 3))
    for dx in offsets:
        for dy in offsets:
            if dx == 0 and dy == 0:
                continue
            draw.text((x + dx, y + dy), word, font=font, fill=stroke_color)
    draw.text((x, y), word, font=font, fill=fill)


# ---------------------------------------------------------------------------
# Main rendering function
# ---------------------------------------------------------------------------

def render_caption_badge_v2(
    text: str,
    highlight_word: str,
    out_png: Path,
    palette_id: str = "white_yellow",
    base_font_size: int = 68,
    max_chars_per_line: int = 20,
    max_lines: int = 2,
    frame_width: int = 1080,
    frame_height: int = 1920,
    y_position: int = 1220,
    highlight_idx: Optional[int] = None,
) -> Path:
    """
    Render a caption badge PNG with:
    - word-by-word highlight of the active spoken word (highlight_idx or highlight_word)
    - larger font for numbers and names (1.18x base size)
    - thick black outline + drop shadow
    - text wrapped to max_chars_per_line, max_lines
    - Safe margins: x in [96, 984], y < 1420 (never in bottom 480 px)
    """
    palette = get_palette(palette_id)
    font_color: tuple = palette["font_color"]
    highlight_color: tuple = palette["highlight_color"]
    stroke_color: tuple = palette["stroke_color"]
    stroke_width: int = max(5, int(palette.get("stroke_width", 5)))

    safe_left = 96
    safe_right = frame_width - 96
    max_line_px = safe_right - safe_left - (stroke_width * 2) - 8

    lines_of_words = _wrap_text(text, max_chars_per_line, max_lines)

    img = Image.new("RGBA", (frame_width, frame_height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    highlight_norm = re.sub(r"[^\w]", "", highlight_word.strip()).lower() if highlight_word else ""
    is_all_caps_input = text.strip().isupper()
    fitted_size = base_font_size
    measured_lines: list[tuple[list[tuple], int, int, int]] = []

    while fitted_size >= 28:
        base_font = _load_font(fitted_size)
        large_font = _load_font(int(fitted_size * 1.18))
        space_bbox = draw.textbbox((0, 0), " ", font=base_font)
        space_w = max(8, space_bbox[2] - space_bbox[0])

        candidate_lines = []
        too_wide = False
        word_global_idx = 0
        for word_list in lines_of_words:
            total_width = 0
            max_h = 0
            word_metrics: list[tuple] = []
            for word in word_list:
                word_clean = re.sub(r"[^\w]", "", word).lower()
                draw_word = word.upper()
                is_first = (word_global_idx == 0)
                if highlight_idx is not None:
                    is_active = (word_global_idx == highlight_idx)
                else:
                    is_active = bool(highlight_norm and (word_clean == highlight_norm or word.strip().lower() == highlight_norm))

                if is_active:
                    chosen_font = _load_font(int(fitted_size * 1.08))
                    chosen_color = highlight_color
                elif (not is_all_caps_input) and is_number_or_name(word, is_first_word=is_first):
                    chosen_font = large_font
                    chosen_color = font_color
                else:
                    chosen_font = base_font
                    chosen_color = font_color

                bbox = draw.textbbox((0, 0), draw_word, font=chosen_font)
                w = bbox[2] - bbox[0]
                h = bbox[3] - bbox[1]
                word_metrics.append((draw_word, chosen_font, chosen_color, w, h, bbox[1]))
                total_width += w
                max_h = max(max_h, h)
                word_global_idx += 1
            total_width += space_w * max(0, len(word_list) - 1)
            if total_width > max_line_px:
                too_wide = True
            candidate_lines.append((word_metrics, total_width, space_w, max_h))

        measured_lines = candidate_lines
        if not too_wide:
            break
        fitted_size -= 4

    line_height = int(fitted_size * 1.42)
    total_text_h = line_height * max(1, len(measured_lines))
    max_y_pos = max(100, 1410 - total_text_h - stroke_width)
    y_pos = max(100, min(y_position, max_y_pos))

    for line_idx, (word_metrics, total_width, space_w, max_h) in enumerate(measured_lines):
        start_x = (frame_width - total_width) // 2
        start_x = max(safe_left, min(start_x, safe_right - total_width))
        y = y_pos + line_idx * line_height

        x = start_x
        for draw_word, chosen_font, chosen_color, w, h, top_off in word_metrics:
            y_aligned = y + (max_h - h) - top_off
            _draw_word_with_stroke(
                draw,
                x,
                y_aligned,
                draw_word,
                chosen_font,
                chosen_color,
                stroke_color,
                stroke_width,
            )
            x += w + space_w

    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_png), "PNG")
    return out_png


def render_hook_banner(
    text: str,
    out_png: Path,
    palette_id: str = "white_yellow",
    frame_width: int = 1080,
    frame_height: int = 1920,
    y_position: int = 235,
) -> Path:
    """
    Render an eye-catching top-screen Hook Header card for the opening 0-2.5s.
    Kept strictly inside [100, 980] horizontally and top zone (y=235..430).
    """
    palette = get_palette(palette_id)
    accent = palette["highlight_color"]
    clean = " ".join(text.strip().upper().split()[:6])
    img = Image.new("RGBA", (frame_width, frame_height), (0, 0, 0, 0))
    if not clean:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(out_png), "PNG")
        return out_png

    draw = ImageDraw.Draw(img)
    lines = _wrap_text(clean, max_chars=20, max_lines=2)
    font_size = 50
    max_px = frame_width - 260
    while font_size >= 30:
        font = _load_font(font_size)
        widths = [draw.textbbox((0, 0), " ".join(ln), font=font)[2] for ln in lines]
        if max(widths, default=0) <= max_px:
            break
        font_size -= 4

    line_strs = [" ".join(ln) for ln in lines]
    line_h = int(font_size * 1.28)
    max_w = max((draw.textbbox((0, 0), s, font=font)[2] for s in line_strs), default=200)
    box_w = min(frame_width - 200, max_w + 56)
    box_h = line_h * len(line_strs) + 34
    bx1 = max(100, (frame_width - box_w) // 2)
    by1 = max(180, min(y_position, 420))
    bx2 = min(frame_width - 100, bx1 + box_w)
    by2 = by1 + box_h

    draw.rounded_rectangle([bx1, by1, bx2, by2], radius=22, fill=(10, 12, 18, 225), outline=accent + (255,), width=4)
    for idx, line_s in enumerate(line_strs):
        bbox = draw.textbbox((0, 0), line_s, font=font)
        tw = bbox[2] - bbox[0]
        tx = bx1 + (box_w - tw) // 2
        ty = by1 + 14 + idx * line_h - bbox[1]
        draw.text((tx + 2, ty + 3), line_s, font=font, fill=(0, 0, 0, 220))
        draw.text((tx, ty), line_s, font=font, fill=accent + (255,))

    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_png), "PNG")
    return out_png


def generate_word_caption_badges(
    narration: str,
    scene_dur: float,
    speech_dur: float,
    out_dir: Path,
    scene_idx: int,
    palette_id: str = "white_yellow",
    smaller_font: bool = False,
) -> list[tuple[Path, float]]:
    """
    Split narration into short punchy 2-4 word phrases and emit one RGBA badge
    per spoken word with active-word highlight synced across speech_dur.
    Returns list of (badge_path, duration_sec) summing to scene_dur.
    """
    words = narration.strip().split()
    if not words:
        p = out_dir / f"badge_{scene_idx:02d}_000.png"
        render_caption_badge_v2("", "", p, palette_id=palette_id)
        return [(p, scene_dur)]

    max_chars = 17 if smaller_font else 20
    base_size = 48 if smaller_font else 64

    # Group words into short readable display phrases (~2-4 words each)
    phrases: list[list[str]] = []
    cur: list[str] = []
    for w in words:
        cand = " ".join(cur + [w])
        if cur and (len(cur) >= 4 or len(cand) > max_chars * 2):
            phrases.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        phrases.append(cur)

    # Distribute speech duration proportionally to word character weight (+ min floor)
    effective_speech = max(0.4, min(scene_dur, speech_dur))
    weights = [max(2, len(re.sub(r"[^\w]", "", w)) + 1) for w in words]
    total_w = float(sum(weights))

    timeline: list[tuple[Path, float]] = []
    word_counter = 0
    for ph in phrases:
        phrase_text = " ".join(ph)
        for local_idx, w in enumerate(ph):
            dur = effective_speech * (weights[word_counter] / total_w)
            b_png = out_dir / f"badge_{scene_idx:02d}_{word_counter:03d}.png"
            render_caption_badge_v2(
                text=phrase_text,
                highlight_word=w,
                out_png=b_png,
                palette_id=palette_id,
                base_font_size=base_size,
                max_chars_per_line=max_chars,
                max_lines=2,
                y_position=1220,
                highlight_idx=local_idx,
            )
            timeline.append((b_png, dur))
            word_counter += 1

    # Extend final word cleanly to cover remaining breathing pause to scene_dur
    if timeline and scene_dur > effective_speech:
        last_p, last_d = timeline[-1]
        timeline[-1] = (last_p, last_d + (scene_dur - effective_speech))

    return timeline


# ---------------------------------------------------------------------------
# Strategy-aware palette picker
# ---------------------------------------------------------------------------

def pick_palette_from_strategy() -> dict:
    """Pick a palette using strategy weights if available, else random."""
    try:
        from strategy_reader import pick_option  # noqa: PLC0415

        palette = pick_option("subtitle_style", PALETTE_LIST)
        if palette:
            return palette
    except Exception:
        pass
    return random.choice(PALETTE_LIST)
