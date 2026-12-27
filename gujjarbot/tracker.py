from .store import Store, VoiceState

SHORT_DROPOUT = 60  # seconds


def _same(a: VoiceState, b: VoiceState) -> bool:
    return (a.channel_id, a.camera, a.screen) == (b.channel_id, b.camera, b.screen)


class Tracker:
    """Turns voice changes into stored stretches.

    Open stretches live only in memory. A saved end time is always correct on
    its own, so a crash needs no repair.
    """

    def __init__(self, store: Store):
        self._store = store
        self._open: dict[tuple[int, int], tuple[int, VoiceState]] = {}
        self._paused_at: int | None = None

    def update(self, guild_id: int, user_id: int, state: VoiceState | None, now: int) -> None:
        """Record what a member is doing now. `None` means they left."""
        key = (guild_id, user_id)
        if key in self._open:
            if state is not None and _same(self._open[key][1], state):
                return
            self._end([key], now)
        if state is not None:
            self._start(state, now)

    def save(self, now: int) -> None:
        """Move every open stretch's end to `now`, unless the connection is lost."""
        if self._paused_at is None:
            self._store.set_end(self._row_ids(), now)

    def pause(self, now: int) -> None:
        """The connection was lost, so nothing after `now` has been seen."""
        if self._paused_at is None:
            self._paused_at = now  # first, so a failed write can't leave the clock running
            self._store.set_end(self._row_ids(), now)

    def resume(self, now: int) -> None:
        if self._paused_at is None:
            return
        long_gap = now - self._paused_at > SHORT_DROPOUT
        self._paused_at = None
        if long_gap:
            self._restart([state for _, state in self._open.values()], now)

    def start_over(self, states: list[VoiceState], now: int, connected: bool = True) -> None:
        """Begin again after startup or a full reconnect. Old stretches keep their saved ends.

        If the connection has already dropped again, stay paused until `resume`.
        """
        self._paused_at = None if connected else now
        self._restart(states, now)

    def start_guild(self, guild_id: int, states: list[VoiceState], now: int) -> None:
        self.stop_guild(guild_id, now)
        for state in states:
            self._start(state, now)

    def stop_guild(self, guild_id: int, now: int) -> None:
        self._end([key for key in self._open if key[0] == guild_id], now)

    def people(self, guild_id: int) -> dict[int, set[int]]:
        """Who is in each of a server's voice channels now."""
        channels: dict[int, set[int]] = {}
        for _, state in self._open.values():
            if state.guild_id == guild_id:
                channels.setdefault(state.channel_id, set()).add(state.user_id)
        return channels

    def _row_ids(self) -> list[int]:
        return [row_id for row_id, _ in self._open.values()]

    def _restart(self, states: list[VoiceState], now: int) -> None:
        self._open.clear()
        for state in states:
            self._start(state, now)

    def _start(self, state: VoiceState, now: int) -> None:
        self._open[state.guild_id, state.user_id] = (self._store.add_stretch(state, now), state)

    def _end(self, keys: list[tuple[int, int]], now: int) -> None:
        # While paused, pause() has already saved the last moment we can vouch for.
        if self._paused_at is None:
            self._store.set_end([self._open[key][0] for key in keys], now)
        for key in keys:
            del self._open[key]
