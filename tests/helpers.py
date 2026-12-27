from datetime import datetime
from zoneinfo import ZoneInfo

from gujjarbot.store import VoiceState

H = 3600
GUILD = 1


def at(text: str) -> int:
    """Turn "2026-12-27 23:00" in Karachi time into Unix seconds."""
    local = datetime.strptime(text, "%Y-%m-%d %H:%M")
    return int(local.replace(tzinfo=ZoneInfo("Asia/Karachi")).timestamp())


END = at("2030-01-01 00:00")


def add(store, start, end, camera=False, screen=False, user=1, channel=10, guild=GUILD, name=None):
    state = VoiceState(guild, user, name or f"user{user}", channel, camera, screen)
    row = store.add_stretch(state, start)
    store.set_end([row], end)
    return row
