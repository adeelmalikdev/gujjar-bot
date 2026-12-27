from dataclasses import dataclass, field

from .store import SavedTimer, Store

EMPTY_FOR = 60  # seconds a room can be empty before its timer stops
COMES_BACK_WITHIN = 300  # seconds the bot can be away and still carry on a timer
SAVE_EVERY = 60


@dataclass(frozen=True)
class PhaseStarted:
    """A focus round or a break began."""

    guild_id: int
    channel_id: int
    focus: bool
    end: int
    people: frozenset[int]
    warned: frozenset[int] = frozenset()  # one more missed round and they're removed
    removed: frozenset[int] = frozenset()  # missed too many rounds in a row


@dataclass(frozen=True)
class TimerStopped:
    guild_id: int
    channel_id: int


Event = PhaseStarted | TimerStopped


@dataclass
class _Timer:
    guild_id: int
    channel_id: int
    focus: bool
    start: int
    end: int
    round_id: int | None
    people: set[int] = field(default_factory=set)
    empty_since: int | None = None


class FocusTimers:
    """Runs the pomodoro timer in each focus room.

    Told who is in voice and what time it is, it answers with what changed.
    """

    def __init__(self, store: Store):
        self._store = store
        self._timers: dict[int, _Timer] = {}  # by channel
        self._paused = False
        self._saved_at = 0

    def set_people(self, guild_id: int, people: dict[int, set[int]], now: int) -> list[Event]:
        """Take in who is in each of a server's voice channels. Repeating it changes nothing."""
        if self._paused:
            return []
        events = []
        for room in self._store.focus_rooms(guild_id):
            here = set(people.get(room.channel_id, ()))
            timer = self._timers.get(room.channel_id)
            if timer is not None:
                self._update_people(timer, here, now)
            elif here:
                events.append(self._begin(guild_id, room.channel_id, True, now, here))
        return events

    def tick(self, now: int) -> list[Event]:
        if self._paused:
            return []
        events = []
        for timer in list(self._timers.values()):
            if timer.empty_since is not None and now - timer.empty_since >= EMPTY_FOR:
                events.append(self._stop(timer, now))
            elif now >= timer.end:
                events.append(self._catch_up(timer, now))
        if now - self._saved_at >= SAVE_EVERY:
            self._seen(now)
        return events

    def remove_room(self, channel_id: int, now: int) -> list[Event]:
        self._store.remove_focus_room(channel_id)
        timer = self._timers.get(channel_id)
        return [self._stop(timer, now)] if timer else []

    def pause(self, now: int) -> None:
        """The connection was lost, so nothing after `now` has been seen."""
        if not self._paused:
            self._paused = True
            self._seen(now)

    def start_over(self, people: dict[int, dict[int, set[int]]], now: int, connected: bool = True) -> list[Event]:
        """Carry on saved timers after startup or a reconnect, and start the others."""
        self._paused = not connected
        if self._paused:
            return []
        self._timers.clear()
        events = []
        for saved in self._store.timers():
            here = set(people.get(saved.guild_id, {}).get(saved.channel_id, ()))
            timer = _Timer(saved.guild_id, saved.channel_id, saved.focus, saved.start, saved.end, saved.round_id, here)
            if here and now - saved.seen_at <= COMES_BACK_WITHIN and self._store.focus_room(saved.channel_id):
                self._timers[saved.channel_id] = timer
            else:
                stopped = self._stop(timer, now)
                if not here:
                    events.append(stopped)
        for guild_id, channels in people.items():
            events += self.set_people(guild_id, channels, now)
        self._seen(now)
        return events

    def _seen(self, now: int) -> None:
        self._store.timers_seen(now)
        self._saved_at = now

    def _update_people(self, timer: _Timer, here: set[int], now: int) -> None:
        timer.people = here
        if here:
            timer.empty_since = None
        elif timer.empty_since is None:
            timer.empty_since = now

    def _begin(self, guild_id: int, channel_id: int, focus: bool, start: int, people: set[int]) -> PhaseStarted:
        room = self._store.focus_room(channel_id)
        end = start + 60 * (room.focus_minutes if focus else room.break_minutes)
        round_id = self._store.add_round(guild_id, channel_id, start, end) if focus else None
        self._store.save_timer(SavedTimer(channel_id, guild_id, focus, start, end, round_id, start))
        self._timers[channel_id] = _Timer(guild_id, channel_id, focus, start, end, round_id, people)
        return PhaseStarted(guild_id, channel_id, focus, end, frozenset(people))

    def _catch_up(self, timer: _Timer, now: int) -> PhaseStarted:
        """Move to the phase running at `now`, keeping to the planned times."""
        while now >= timer.end:
            empty_since = timer.empty_since
            event = self._begin(timer.guild_id, timer.channel_id, not timer.focus, timer.end, timer.people)
            timer = self._timers[timer.channel_id]
            timer.empty_since = empty_since
        return event

    def _stop(self, timer: _Timer, now: int) -> TimerStopped:
        if timer.round_id is not None:
            self._store.cut_round(timer.round_id, now)
        self._store.delete_timer(timer.channel_id)
        self._store.clear_misses(timer.channel_id)
        self._timers.pop(timer.channel_id, None)
        return TimerStopped(timer.guild_id, timer.channel_id)
