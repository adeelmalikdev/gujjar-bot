import unicodedata

from .periods import Period
from .store import FocusTotal, Total

TOP = 10
NAME_LENGTH = 16
EMPTY = "No points yet. Turn on your camera or share your screen in a study channel, and the first spot is yours."
EMPTY_FOCUS = "No focus time yet. Join a focus room, and the first spot is yours."
LEFT_TO_RIGHT = "\u200e"
JOINERS = "\u200c\u200d"  # used inside Urdu words and emoji


def leaderboard_text(totals: list[Total], viewer_id: int, viewer_name: str) -> str:
    if not totals:
        return EMPTY
    shown = totals[:TOP]
    penalties = any(total.penalty_seconds for total in shown)
    rows = [
        [f"{rank}. {_clean(total.name)}", _points(total.seconds), *_hours(total), *([_texting(total)] if penalties else [])]
        for rank, total in enumerate(shown, 1)
    ]
    rank, total = find(totals, viewer_id)
    standing = f"#{rank}, {_points(total.seconds)}" if total else "no points yet"
    return _block([*_table(rows), "", f"{_clean(viewer_name)}: {standing}"])


def member_text(user_id: int, by_period: dict[Period, list[Total]]) -> str:
    rows = []
    for period, totals in by_period.items():
        rank, total = find(totals, user_id)
        total = total or Total(user_id, "", 0, 0, 0)
        standing = f"#{rank}" if rank else "no rank"
        rows.append([period.value, _points(total.seconds), *_hours(total), standing, _texting(total)])
    return _block(_table(rows))


def focus_text(totals: list[FocusTotal], viewer_id: int, viewer_name: str) -> str:
    if not totals:
        return EMPTY_FOCUS
    rows = [[f"{rank}. {_clean(t.name)}", duration(t.seconds)] for rank, t in enumerate(totals[:TOP], 1)]
    rank, total = find(totals, viewer_id)
    standing = f"#{rank}, {duration(total.seconds)}" if total else "no focus time yet"
    return _block([*_table(rows), "", f"{_clean(viewer_name)}: {standing}"])


def focus_member_text(user_id: int, by_period: dict[Period, list[FocusTotal]]) -> str:
    rows = []
    for period, totals in by_period.items():
        rank, total = find(totals, user_id)
        rows.append([period.value, duration(total.seconds) if total else "0m", f"#{rank}" if rank else "no rank"])
    return _block(_table(rows))


def duration(seconds: int) -> str:
    """18h 20m, 5m or under 1m."""
    hours, minutes = seconds // 3600, seconds % 3600 // 60
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m" if minutes else "under 1m"


def find(totals: list, user_id: int) -> tuple:
    """Someone's rank and total, or two Nones."""
    return next(((rank, t) for rank, t in enumerate(totals, 1) if t.user_id == user_id), (None, None))


def _points(seconds: int) -> str:
    return f"{seconds / 3600:.1f} pts"


def _hours(total: Total) -> list[str]:
    def short(seconds: int) -> str:
        return f"{seconds / 3600:.1f}".removesuffix(".0") + "h"

    return [f"camera {short(total.camera_seconds)}", f"screen {short(total.screen_seconds)}"]


def _texting(total: Total) -> str:
    return f"texting -{total.penalty_seconds / 3600:.1f}" if total.penalty_seconds else "texting 0"


def _clean(name: str) -> str:
    """Make a display name safe for a code block: no backticks, line breaks or hidden controls."""
    name = "".join(" " if c.isspace() else c for c in name.replace("`", "'"))
    name = "".join(c for c in name if c in JOINERS or not unicodedata.category(c).startswith("C"))
    name = name.strip()[:NAME_LENGTH].strip() or "Unknown"
    if any(unicodedata.bidirectional(c) in ("R", "AL") for c in name):
        name = LEFT_TO_RIGHT + name + LEFT_TO_RIGHT
    return name


def _width(text: str) -> int:
    """How many monospace columns the text takes up."""
    hidden = ("Mn", "Me", "Cf")
    return sum(
        0 if unicodedata.category(c) in hidden else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text
    )


def _table(rows: list[list[str]]) -> list[str]:
    """Line up columns three spaces apart. The second column, points, is right-aligned."""
    widths = [max(map(_width, column)) for column in zip(*rows)]
    lines = []
    for row in rows:
        cells = []
        for i, (cell, width) in enumerate(zip(row, widths)):
            padding = " " * (width - _width(cell))
            cells.append(padding + cell if i == 1 else cell + padding)
        lines.append("   ".join(cells).rstrip())
    return lines


def _block(lines: list[str]) -> str:
    return "\n".join(["```", *lines, "```"])
