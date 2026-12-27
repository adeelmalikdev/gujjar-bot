"""Draws a leaderboard as a PNG, from plain data."""

import io
import threading
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features

ASSETS = Path(__file__).parent / "assets"
AUBERGINE, RANI, MINT, MARIGOLD = "#1E1026", "#C00D52", "#7FE3D4", "#FFC233"
LIGHT, MUTED, PENALTY, LINE = "#F2F0F4", "#C9C5CF", "#FF8FB5", "#3A2C44"
PHOTO_COLOURS = [(RANI, "white"), (MINT, AUBERGINE), (MARIGOLD, AUBERGINE), (LIGHT, AUBERGINE)]

WIDTH, MARGIN = 1600, 88
RIGHT = WIDTH - MARGIN
PODIUM_TOP, PODIUM_BOTTOM = 290, 960
STEP_WIDTH, STEP_GAP = 456, 28
STEPS = [(1, 256, MARIGOLD, AUBERGINE, 108), (0, 184, MINT, AUBERGINE, 84), (2, 136, RANI, "white", 84)]
LIST_TOP, ROW_HEIGHT = 1004, 126
BAND_HEIGHT = 152
PHOTO_X, NAME_X, PHOTO_SIZE = 192, 316, 88
NOTE_RIGHT = 1236
SMOOTH = 4  # shapes are drawn this much larger, then shrunk

# Font files keep a drawing position, so two threads can't share them.
_lock = threading.Lock()
_can_shape = features.check("raqm") and features.check("fribidi")


@dataclass(frozen=True)
class Row:
    rank: int | None  # None if they have nothing yet
    name: str
    value: str
    note: str = ""
    photo: bytes | None = None


@dataclass(frozen=True)
class Board:
    title: str
    subtitle: str
    rows: tuple[Row, ...]  # up to ten, best first
    viewer: Row


def draw(board: Board) -> bytes:
    with _lock:
        return _draw(board)


def shown_name(name: str) -> str:
    """The name without line breaks, hidden controls or characters the fonts don't have."""
    with _lock:
        return _shown_name(name)


@lru_cache(maxsize=64)
def _font(file: str, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(ASSETS / file, size)
    if weight is not None:
        font.set_variation_by_axes([weight])
    return font


def _title_font(size: int) -> ImageFont.FreeTypeFont:
    return _font("Lalezar-Regular.ttf", size)


def _text_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return _font("HankenGrotesk.ttf", size, 700 if bold else 500)


def _name_font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return _font("NotoNaskhArabic.ttf", size, 700) if _is_arabic(name) else _text_font(size, bold=True)


def _is_arabic(text: str) -> bool:
    return any(unicodedata.name(c, "").startswith("ARABIC") for c in text)


def _has(font: ImageFont.FreeTypeFont, character: str) -> bool:
    """Whether the font can draw this, rather than a box."""
    mask, box = font.getmask(character), font.getmask("\U0010ffff")
    return mask.size != box.size or bytes(mask) != bytes(box)


def _shown_name(name: str) -> str:
    # NFKC turns styled letters, such as 𝓐𝓵𝓲, into plain ones.
    name = " ".join(unicodedata.normalize("NFKC", name).split())
    joiners = "\u200c\u200d" if _is_arabic(name) else ""  # Urdu words use them
    name = "".join(c for c in name if c in joiners or not unicodedata.category(c).startswith("C"))
    font = _name_font(name, 52)
    name = "".join(c for c in name if c == " " or _has(font, c))
    name = " ".join(name.split()).strip("\u200c\u200d ")
    return name if any(unicodedata.category(c)[0] in "LNPS" for c in name) else "Member"


def first_letter(name: str) -> str:
    """The first letter or digit, or the first character if there's neither."""
    return next((c for c in name if c.isalnum()), name[0]).upper()


def _fit(text: str, font: ImageFont.FreeTypeFont, width: float) -> str:
    if font.getlength(text) <= width:
        return text
    while text and font.getlength(text + "…") > width:
        text = text[:-1].rstrip()
    return text + "…"


def _draw(board: Board) -> bytes:
    listed = board.rows[3:]
    if listed:
        bottom = LIST_TOP + ROW_HEIGHT * len(listed)
    else:
        bottom = LIST_TOP if board.rows else PODIUM_TOP
    image = Image.new("RGB", (WIDTH, bottom + 24 + BAND_HEIGHT), AUBERGINE)
    pen = ImageDraw.Draw(image)
    _stripes(image)
    pen.text((MARGIN, 158), board.title, "white", _title_font(112), anchor="ls")
    pen.text((MARGIN, 240), board.subtitle, MUTED, _text_font(48), anchor="ls")
    for index, row in enumerate(board.rows[:3]):
        _podium_step(image, pen, index, row)
    for index, row in enumerate(listed):
        top = LIST_TOP + ROW_HEIGHT * index
        pen.rectangle((MARGIN, top, RIGHT - 1, top + 1), LINE)
        _line(image, pen, top + ROW_HEIGHT // 2, row, PHOTO_COLOURS[(index + 3) % 4])
    top = image.height - BAND_HEIGHT
    pen.rectangle((0, top, WIDTH, image.height), RANI)
    _line(image, pen, top + BAND_HEIGHT // 2, board.viewer, PHOTO_COLOURS[2], rank_colour="white", suffix="(you)")
    file = io.BytesIO()
    image.save(file, "PNG")
    return file.getvalue()


def _stripes(image: Image.Image) -> None:
    left, height = WIDTH - 400, 260
    layer = Image.new("RGB", (400 * SMOOTH, height * SMOOTH), AUBERGINE)
    pen = ImageDraw.Draw(layer)
    for corners, colour in [
        ([(0, 120), (320, 0), (400, 0), (400, 32), (0, 184)], MINT),
        ([(0, 212), (400, 60), (400, 124), (42, 260), (0, 260)], MARIGOLD),
    ]:
        pen.polygon([(x * SMOOTH, y * SMOOTH) for x, y in corners], colour)
    image.paste(layer.resize((400, height), Image.Resampling.LANCZOS), (left, 0))


def _podium_step(image: Image.Image, pen: ImageDraw.ImageDraw, index: int, row: Row) -> None:
    place, height, colour, ink, radius = STEPS[index]
    left = MARGIN + place * (STEP_WIDTH + STEP_GAP)
    middle, top = left + STEP_WIDTH // 2, PODIUM_BOTTOM - height
    pen.rectangle((left, top, left + STEP_WIDTH - 1, PODIUM_BOTTOM - 1), colour)
    pen.text((middle, top + height // 2 + 4), str(index + 1), ink, _title_font(120), anchor="mm")
    pen.text((middle, top - 40), row.value, MUTED, _text_font(50), anchor="ms")
    _name(pen, (middle, top - 108), row.name, 56, STEP_WIDTH - 16, anchor="ms")
    _photo(image, pen, (middle, top - 182 - radius), 2 * radius, row, PHOTO_COLOURS[index])


def _line(
    image: Image.Image,
    pen: ImageDraw.ImageDraw,
    middle: int,
    row: Row,
    colours: tuple[str, str],
    rank_colour: str = MUTED,
    suffix: str = "",
) -> None:
    rank, bold = "–" if row.rank is None else str(row.rank), _text_font(52, bold=True)
    pen.text((MARGIN, middle), rank, rank_colour, bold, anchor="lm")
    shift = max(0, int(MARGIN + bold.getlength(rank) + 20 - PHOTO_X))  # only for very long ranks
    _photo(image, pen, (PHOTO_X + shift + PHOTO_SIZE // 2, middle), PHOTO_SIZE, row, colours)
    pen.text((RIGHT, middle), row.value, "white", bold, anchor="rm")
    limit = RIGHT - bold.getlength(row.value)
    if row.note:
        small = _text_font(44)
        pen.text((NOTE_RIGHT, middle), row.note, PENALTY, small, anchor="rm")
        limit = min(limit, NOTE_RIGHT - small.getlength(row.note))
    if suffix:
        limit -= bold.getlength(" " + suffix)
    left = NAME_X + shift
    end = left + _name(pen, (left, middle), row.name, 52, limit - 36 - left, anchor="lm")
    if suffix:
        pen.text((end + bold.getlength(" "), middle), suffix, "white", bold, anchor="lm")


def _name(pen: ImageDraw.ImageDraw, at: tuple[int, int], name: str, size: int, width: float, anchor: str) -> float:
    """Draw a name in the space there is. Returns how wide it came out."""
    name = _shown_name(name)
    font = _name_font(name, size)
    shaping = {"direction": "rtl", "language": "ur"} if _can_shape and _is_arabic(name) else {}
    fitted = _fit(name, font, width)
    pen.text(at, fitted, "white", font, anchor=anchor, **shaping)
    return font.getlength(fitted)


def _photo(
    image: Image.Image, pen: ImageDraw.ImageDraw, centre: tuple[int, int], size: int, row: Row, colours: tuple[str, str]
) -> None:
    corner = (centre[0] - size // 2, centre[1] - size // 2)
    picture = _open_photo(row.photo, size)
    circle = Image.new("L", (size * SMOOTH, size * SMOOTH))
    ImageDraw.Draw(circle).ellipse((0, 0, size * SMOOTH - 1, size * SMOOTH - 1), 255)
    circle = circle.resize((size, size), Image.Resampling.LANCZOS)
    image.paste(picture or Image.new("RGB", (size, size), colours[0]), corner, circle)
    if picture is None:
        name = _shown_name(row.name)
        letter, font = first_letter(name), _title_font(size // 2)
        if not _has(font, letter):
            font = _name_font(name, size // 2)
        pen.text((centre[0], centre[1] + size // 40), letter, colours[1], font, anchor="mm")


def _open_photo(data: bytes | None, size: int) -> Image.Image | None:
    if data is None:
        return None
    try:
        picture = Image.open(io.BytesIO(data)).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    except Exception:  # Pillow raises many kinds of error for a bad file
        return None
    background = Image.new("RGBA", (size, size), AUBERGINE)
    return Image.alpha_composite(background, picture).convert("RGB")
