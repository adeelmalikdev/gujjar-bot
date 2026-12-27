import sqlite3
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
