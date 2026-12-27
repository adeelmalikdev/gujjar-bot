from datetime import datetime
from zoneinfo import ZoneInfo


def at(text: str) -> int:
    """Turn "2026-12-27 23:00" in Karachi time into Unix seconds."""
    local = datetime.strptime(text, "%Y-%m-%d %H:%M")
    return int(local.replace(tzinfo=ZoneInfo("Asia/Karachi")).timestamp())
