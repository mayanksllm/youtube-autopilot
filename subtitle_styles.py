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
    """Draw *word* at (x, y) with a thick black outline."""
    offsets = range(-stroke_width, stroke_width + 1)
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
    base_font_size: int = 64,
    max_chars_per_line: int = 20,
    max_lines: int = 2,
    frame_width: int = 1080,
    frame_height: int = 1920,
    y_position: int = 1200,
) -> Path:
    """
    Render a caption badge PNG with:
    - word-by-word highlight of the spoken word (highlight_word)
    - larger font for numbers and names (1.25× base size)
    - thick black outline
    - text wrapped to max_chars_per_line, max_lines
    - positioned to avoid bottom 480 px and within 90 px of edges

    Safe margins: x in [90, 990], y in [0, 1440]
    Text centered horizontally. y_position clamped to [100, 1350].
    """
    palette = get_palette(palette_id)
    font_color: tuple = palette["font_color"]
    highlight_color: tuple = palette["highlight_color"]
    stroke_color: tuple = palette["stroke_color"]
    stroke_width: int = palette["stroke_width"]

    # Safe horizontal and vertical bounds (leave room for stroke_width + margin)
    safe_left = 96
    safe_right = frame_width - 96
    max_line_px = safe_right - safe_left - (stroke_width * 2)

    # Wrap text into lines of words (keep original casing until measuring/drawing)
    lines_of_words = _wrap_text(text, max_chars_per_line, max_lines)

    # Create transparent RGBA image
    img = Image.new("RGBA", (frame_width, frame_height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Measure and shrink font size if any line exceeds safe horizontal width
    highlight_norm = highlight_word.strip().lower()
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
                if word_clean == highlight_norm or word.strip().lower() == highlight_norm:
                    chosen_font = base_font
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
    # Clamp y_position so all lines + stroke stay well above bottom 480px zone (y < 1440)
    max_y_pos = max(100, 1420 - total_text_h - stroke_width)
    y_pos = max(100, min(y_position, max_y_pos))

    for line_idx, (word_metrics, total_width, space_w, max_h) in enumerate(measured_lines):
        start_x = (frame_width - total_width) // 2
        start_x = max(safe_left, min(start_x, safe_right - total_width))
        y = y_pos + line_idx * line_height

        x = start_x
        for draw_word, chosen_font, chosen_color, w, h, top_off in word_metrics:
            # Align words to common bottom baseline so mixed sizes sit cleanly on one line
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

    # Save output
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_png), "PNG")
    return out_png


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
