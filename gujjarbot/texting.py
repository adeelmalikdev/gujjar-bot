from dataclasses import dataclass

from .periods import Period, period_start
from .store import Store


@dataclass(frozen=True)
class Warned:
    penalty_seconds: int  # what the next message will cost


@dataclass(frozen=True)
class Charged:
    seconds: int
    left: int


def judge(
    store: Store, guild_id: int, channel_id: int, user_id: int, message_id: int, sent_at: int, now: int
) -> Warned | Charged | None:
    """Warn or charge someone for a message, or None if it was free.

    Save the tracker first, so points still being earned are included.
    """
    room = store.focus_room(channel_id)
    if room is None or not room.penalty_seconds or channel_id in store.excluded(guild_id):
        return None
    if not store.in_round(channel_id, sent_at):
        return None
    today = period_start(Period.TODAY, sent_at)
    if not store.warned(channel_id, user_id, today, sent_at + 1):
        recorded = store.add_texting(message_id, guild_id, channel_id, user_id, sent_at, True, 0)
        return Warned(room.penalty_seconds) if recorded else None
    # Discord's clock can be a little ahead of ours.
    balance = store.balance(guild_id, user_id, max(now, sent_at) + 1)
    cost = min(room.penalty_seconds, balance)
    recorded = store.add_texting(message_id, guild_id, channel_id, user_id, sent_at, False, cost)
    return Charged(cost, balance - cost) if recorded else None
