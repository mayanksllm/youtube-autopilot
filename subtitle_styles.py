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


def is_number_or_name(word: str) -> bool:
    """Return True if word is a number or looks like a proper noun."""
    cleaned = re.sub(r"[^\w]", "", word)
    return bool(re.match(r"^\d+", cleaned)) or (
        len(cleaned) > 2 and cleaned[0].isupper()
    )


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
    Split *text* into at most *max_lines* lines, each holding at most
    *max_chars* characters. Returns a list of lists-of-words (one list per line).
    """
    words = text.split()
    lines: list[list[str]] = []
    current_line: list[str] = []
    current_len = 0

    for word in words:
        word_len = len(word)
        # +1 for the space between words
        needed = current_len + word_len + (1 if current_line else 0)
        if needed <= max_chars or not current_line:
            current_line.append(word)
            current_len = needed
        else:
            lines.append(current_line)
            if len(lines) >= max_lines:
                break
            current_line = [word]
            current_len = word_len

    if current_line and len(lines) < max_lines:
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

    # Fonts
    base_font = _load_font(base_font_size)
    large_font = _load_font(int(base_font_size * 1.25))

    # Wrap text into lines of words
    lines_of_words = _wrap_text(text, max_chars_per_line, max_lines)

    # Create transparent RGBA image
    img = Image.new("RGBA", (frame_width, frame_height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Clamp y_position to safe range
    y_pos = max(100, min(y_position, 1350))

    # --- Render each line ---
    line_height = int(base_font_size * 1.5)
    highlight_norm = highlight_word.strip().lower()

    for line_idx, word_list in enumerate(lines_of_words):
        # Measure total line width to center it
        total_width = 0
        word_metrics: list[tuple] = []  # (word, font, fill, w, h)

        for word in word_list:
            word_clean = re.sub(r"[^\w]", "", word).lower()
            if word_clean == highlight_norm or word.strip().lower() == highlight_norm:
                chosen_font = base_font
                chosen_color = highlight_color
            elif is_number_or_name(word):
                chosen_font = large_font
                chosen_color = font_color
            else:
                chosen_font = base_font
                chosen_color = font_color

            bbox = draw.textbbox((0, 0), word, font=chosen_font)
            w = bbox[2] - bbox[0]
            h = bbox[3] - bbox[1]
            word_metrics.append((word, chosen_font, chosen_color, w, h))
            total_width += w

        # Add inter-word spacing (use a space glyph width)
        space_bbox = draw.textbbox((0, 0), " ", font=base_font)
        space_w = space_bbox[2] - space_bbox[0]
        gap_total = space_w * max(0, len(word_list) - 1)
        total_width += gap_total

        # Starting x — clamped to safe margins [90, 990]
        start_x = (frame_width - total_width) // 2
        start_x = max(90, min(start_x, 990))

        # y for this line
        y = y_pos + line_idx * line_height

        x = start_x
        for word, chosen_font, chosen_color, w, h in word_metrics:
            # Clamp x to [90, 990]
            x_clamped = max(90, min(x, 990))
            _draw_word_with_stroke(
                draw,
                x_clamped,
                y,
                word,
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
