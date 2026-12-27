import sqlite3
from bisect import bisect_right
from dataclasses import dataclass

SCHEMA = """
CREATE TABLE IF NOT EXISTS stretches (
    id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    start_at INTEGER NOT NULL,
    end_at INTEGER NOT NULL,
    camera INTEGER NOT NULL,
    screen INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS stretches_by_time ON stretches (guild_id, end_at);
CREATE TABLE IF NOT EXISTS members (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS excluded_channels (
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, channel_id)
);
CREATE TABLE IF NOT EXISTS texting (
    message_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    at INTEGER NOT NULL,
    warning INTEGER NOT NULL,
    seconds INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS texting_by_time ON texting (guild_id, user_id, at);
CREATE TABLE IF NOT EXISTS focus_rooms (
    channel_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    focus_minutes INTEGER NOT NULL,
    break_minutes INTEGER NOT NULL,
    penalty_seconds INTEGER NOT NULL,
    presence_limit INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS focus_rounds (
    id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    start_at INTEGER NOT NULL,
    end_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS focus_rounds_by_time ON focus_rounds (channel_id, end_at);
CREATE TABLE IF NOT EXISTS timers (
    channel_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    focus INTEGER NOT NULL,
    start_at INTEGER NOT NULL,
    end_at INTEGER NOT NULL,
    round_id INTEGER,
    seen_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS misses (
    channel_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (channel_id, user_id)
);
CREATE TABLE IF NOT EXISTS round_messages (
    channel_id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL
);
"""

# Each stretch has one fixed camera/screen state, so a stretch with both on
# adds its length to `seconds` once. Hours and penalties are added up apart, so
# several of one can't multiply the other.
TOTALS = """
WITH excluded AS (SELECT channel_id FROM excluded_channels WHERE guild_id = :guild),
earned AS (
    SELECT user_id, SUM(length) AS seconds,
           SUM(length * camera) AS camera_seconds, SUM(length * screen) AS screen_seconds
    FROM (
        SELECT user_id, camera, screen, MIN(end_at, :until) - MAX(start_at, :since) AS length
        FROM stretches
        WHERE guild_id = :guild
          AND end_at > :since AND start_at < :until
          AND (camera OR screen)
          AND channel_id NOT IN excluded
    )
    WHERE length > 0
    GROUP BY user_id
),
lost AS (
    SELECT user_id, SUM(seconds) AS seconds
    FROM texting
    WHERE guild_id = :guild AND at >= :since AND at < :until AND seconds > 0
      AND channel_id NOT IN excluded
    GROUP BY user_id
)
SELECT user_id, COALESCE(name, 'Unknown') AS name,
       MAX(COALESCE(earned.seconds, 0) - COALESCE(lost.seconds, 0), 0) AS net,
       COALESCE(camera_seconds, 0), COALESCE(screen_seconds, 0), COALESCE(lost.seconds, 0)
FROM (SELECT user_id FROM earned UNION SELECT user_id FROM lost)
LEFT JOIN earned USING (user_id)
LEFT JOIN lost USING (user_id)
LEFT JOIN (SELECT user_id, name FROM members WHERE guild_id = :guild) USING (user_id)
ORDER BY net DESC, name COLLATE NOCASE, user_id
"""


@dataclass(frozen=True)
class VoiceState:
    guild_id: int
    user_id: int
    name: str
    channel_id: int
    camera: bool
    screen: bool


@dataclass(frozen=True)
class Total:
    user_id: int
    name: str
    seconds: int  # camera or screen on, overlap counted once, minus penalties, never below 0
    camera_seconds: int
    screen_seconds: int
    penalty_seconds: int = 0


@dataclass(frozen=True)
class FocusTotal:
    user_id: int
    name: str
    seconds: int


@dataclass(frozen=True)
class FocusRoom:
    guild_id: int
    channel_id: int
    focus_minutes: int
    break_minutes: int
    penalty_seconds: int = 360  # per message, 3600 to a point
    presence_limit: int = 3  # missed rounds in a row before removal, 0 for never


@dataclass(frozen=True)
class SavedTimer:
    channel_id: int
    guild_id: int
    focus: bool
    start: int
    end: int
    round_id: int | None  # None during a break
    seen_at: int  # when the bot was last known to be running


class _Rounds:
    """One channel's focus rounds, added in order of start time."""

    def __init__(self):
        self._starts: list[int] = []
        self._ends: list[int] = []
        self._before: list[int] = []  # focus seconds before each round

    def add(self, start: int, end: int) -> None:
        if self._ends:
            start = max(start, self._ends[-1])  # never count a moment twice
        if start < end:
            self._before.append(self._before[-1] + self._ends[-1] - self._starts[-1] if self._ends else 0)
            self._starts.append(start)
            self._ends.append(end)

    def until(self, at: int) -> int:
        """Focus seconds up to a moment."""
        i = bisect_right(self._starts, at) - 1
        return self._before[i] + min(at, self._ends[i]) - self._starts[i] if i >= 0 else 0


class Store:
    """The SQLite file. Every change is committed before the method returns."""

    def __init__(self, path: str):
        self._db = sqlite3.connect(path)
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def add_stretch(self, state: VoiceState, start: int) -> int:
        with self._db:
            self._db.execute(
                "INSERT INTO members VALUES (?, ?, ?) "
                "ON CONFLICT (guild_id, user_id) DO UPDATE SET name = excluded.name",
                (state.guild_id, state.user_id, state.name),
            )
            cursor = self._db.execute(
                "INSERT INTO stretches (guild_id, user_id, channel_id, start_at, end_at, camera, screen) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (state.guild_id, state.user_id, state.channel_id, start, start, state.camera, state.screen),
            )
        return cursor.lastrowid

    def set_end(self, row_ids: list[int], end: int) -> None:
        with self._db:
            self._db.executemany(
                "UPDATE stretches SET end_at = MAX(end_at, ?) WHERE id = ?",
                [(end, row_id) for row_id in row_ids],
            )

    def totals(self, guild_id: int, since: int, until: int) -> list[Total]:
        rows = self._db.execute(TOTALS, {"guild": guild_id, "since": since, "until": until})
        return [Total(*row) for row in rows]

    def balance(self, guild_id: int, user_id: int, until: int) -> int:
        """One person's all-time points, in seconds."""
        return next((t.seconds for t in self.totals(guild_id, 0, until) if t.user_id == user_id), 0)

    # Texting during focus

    def add_texting(
        self, message_id: int, guild_id: int, channel_id: int, user_id: int, at: int, warning: bool, seconds: int
    ) -> bool:
        """Record a warning or penalty. False if this message already has one."""
        with self._db:
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO texting VALUES (?, ?, ?, ?, ?, ?, ?)",
                (message_id, guild_id, channel_id, user_id, at, warning, seconds),
            )
        return cursor.rowcount == 1

    def warned(self, channel_id: int, user_id: int, since: int, until: int) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM texting WHERE channel_id = ? AND user_id = ? AND warning AND at >= ? AND at < ?",
            (channel_id, user_id, since, until),
        ).fetchone()
        return row is not None

    # Excluded channels

    def exclude(self, guild_id: int, channel_id: int) -> None:
        with self._db:
            self._db.execute("INSERT OR IGNORE INTO excluded_channels VALUES (?, ?)", (guild_id, channel_id))

    def include(self, guild_id: int, channel_id: int) -> None:
        with self._db:
            self._db.execute(
                "DELETE FROM excluded_channels WHERE guild_id = ? AND channel_id = ?", (guild_id, channel_id)
            )

    def excluded(self, guild_id: int) -> set[int]:
        rows = self._db.execute("SELECT channel_id FROM excluded_channels WHERE guild_id = ?", (guild_id,))
        return {channel_id for (channel_id,) in rows}

    # Focus rooms

    def set_focus_room(self, room: FocusRoom) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO focus_rooms VALUES (?, ?, ?, ?, ?, ?)",
                (
                    room.channel_id,
                    room.guild_id,
                    room.focus_minutes,
                    room.break_minutes,
                    room.penalty_seconds,
                    room.presence_limit,
                ),
            )

    def remove_focus_room(self, channel_id: int) -> None:
        with self._db:
            self._db.execute("DELETE FROM focus_rooms WHERE channel_id = ?", (channel_id,))

    def focus_room(self, channel_id: int) -> FocusRoom | None:
        return next((room for room in self.focus_rooms() if room.channel_id == channel_id), None)

    def focus_rooms(self, guild_id: int | None = None) -> list[FocusRoom]:
        """The focus rooms in one server, or in every server."""
        rows = self._db.execute(
            "SELECT guild_id, channel_id, focus_minutes, break_minutes, penalty_seconds, presence_limit "
            "FROM focus_rooms WHERE ?1 IS NULL OR guild_id = ?1 ORDER BY channel_id",
            (guild_id,),
        )
        return [FocusRoom(*row) for row in rows]

    # Focus rounds

    def add_round(self, guild_id: int, channel_id: int, start: int, end: int) -> int:
        with self._db:
            cursor = self._db.execute(
                "INSERT INTO focus_rounds (guild_id, channel_id, start_at, end_at) VALUES (?, ?, ?, ?)",
                (guild_id, channel_id, start, end),
            )
        return cursor.lastrowid

    def cut_round(self, round_id: int, end: int) -> None:
        """End a round early. Never makes it longer."""
        with self._db:
            self._db.execute("UPDATE focus_rounds SET end_at = MIN(end_at, ?) WHERE id = ?", (end, round_id))

    def in_round(self, channel_id: int, at: int) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM focus_rounds WHERE channel_id = ? AND start_at <= ? AND end_at > ?", (channel_id, at, at)
        ).fetchone()
        return row is not None

    def focus_totals(self, guild_id: int, since: int, until: int) -> list[FocusTotal]:
        """Time in voice while a focus round ran in the same channel.

        A round is stored with its planned end. Voice time never passes the
        present, so the overlap can't count anything early.
        """
        window = {"guild": guild_id, "since": since, "until": until}
        rounds: dict[int, _Rounds] = {}
        for channel_id, start, end in self._db.execute(
            "SELECT channel_id, start_at, end_at FROM focus_rounds "
            "WHERE guild_id = :guild AND end_at > :since AND start_at < :until ORDER BY start_at",
            window,
        ):
            rounds.setdefault(channel_id, _Rounds()).add(start, end)
        seconds: dict[int, int] = {}
        for user_id, channel_id, start, end in self._db.execute(
            "SELECT user_id, channel_id, MAX(start_at, :since), MIN(end_at, :until) FROM stretches "
            "WHERE guild_id = :guild AND end_at > :since AND start_at < :until",
            window,
        ):
            if channel_id in rounds:
                ran = rounds[channel_id]
                seconds[user_id] = seconds.get(user_id, 0) + ran.until(end) - ran.until(start)
        names = dict(self._db.execute("SELECT user_id, name FROM members WHERE guild_id = ?", (guild_id,)))
        totals = [FocusTotal(user_id, names[user_id], total) for user_id, total in seconds.items() if total]
        return sorted(totals, key=lambda t: (-t.seconds, t.name.casefold(), t.user_id))

    # Running timers, kept so a restart can carry on

    def save_timer(self, timer: SavedTimer) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO timers VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    timer.channel_id,
                    timer.guild_id,
                    timer.focus,
                    timer.start,
                    timer.end,
                    timer.round_id,
                    timer.seen_at,
                ),
            )

    def delete_timer(self, channel_id: int) -> None:
        with self._db:
            self._db.execute("DELETE FROM timers WHERE channel_id = ?", (channel_id,))

    def timers(self) -> list[SavedTimer]:
        rows = self._db.execute("SELECT * FROM timers ORDER BY channel_id")
        return [SavedTimer(row[0], row[1], bool(row[2]), *row[3:]) for row in rows]

    def timers_seen(self, now: int) -> None:
        with self._db:
            self._db.execute("UPDATE timers SET seen_at = ?", (now,))

    # Focus rounds missed in a row

    def misses(self, channel_id: int) -> dict[int, int]:
        return dict(self._db.execute("SELECT user_id, count FROM misses WHERE channel_id = ?", (channel_id,)))

    def set_misses(self, channel_id: int, user_id: int, count: int) -> None:
        with self._db:
            if count:
                self._db.execute("INSERT OR REPLACE INTO misses VALUES (?, ?, ?)", (channel_id, user_id, count))
            else:
                self._db.execute("DELETE FROM misses WHERE channel_id = ? AND user_id = ?", (channel_id, user_id))

    def clear_misses(self, channel_id: int) -> None:
        with self._db:
            self._db.execute("DELETE FROM misses WHERE channel_id = ?", (channel_id,))

    # The round message now showing in each room

    def round_message(self, channel_id: int) -> int | None:
        row = self._db.execute("SELECT message_id FROM round_messages WHERE channel_id = ?", (channel_id,)).fetchone()
        return row[0] if row else None

    def set_round_message(self, channel_id: int, message_id: int | None) -> None:
        with self._db:
            if message_id is None:
                self._db.execute("DELETE FROM round_messages WHERE channel_id = ?", (channel_id,))
            else:
                self._db.execute("INSERT OR REPLACE INTO round_messages VALUES (?, ?)", (channel_id, message_id))
