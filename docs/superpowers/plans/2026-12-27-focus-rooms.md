# Focus Rooms Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add pomodoro rooms with texting penalties and a presence check to Gujjar Bot, and show both leaderboards as images.

**Architecture:** The rules live in plain Python that takes the time as an argument: `focus.py` runs the timers and presence, `texting.py` decides warnings and penalties, and `store.py` keeps everything in the existing SQLite file. `focus_discord.py` turns their results into messages, buttons and removals. `images.py` draws a board from plain data, and `boards.py` holds the leaderboard commands.

**Tech Stack:** Python 3.11+, discord.py 2.7.1, SQLite, Pillow 13.0.0, pytest.

**Spec:** `docs/superpowers/specs/2026-12-27-focus-rooms-design.md`

## Global Constraints

- Write everything fresh. Copy no code from LionBot.
- Never read, log or store message text. Nothing may touch `message.content`.
- The three privileged intents stay off. The intents are `guilds`, `voice_states` and `guild_messages`.
- The database only gains new tables. No existing table changes.
- Penalties are stored in seconds of study: 0.1 points is 360 seconds.
- Days start at midnight in Asia/Karachi (`period_start(Period.TODAY, at)`).
- Colours: aubergine `#1E1026`, rani `#C00D52`, mint `#7FE3D4`, marigold `#FFC233`, light `#F2F0F4`, muted `#C9C5CF`, penalty pink `#FF8FB5`.
- Every reply to an admin command, error or Present press is ephemeral.
- The repository is public: no tokens, account details or member names.
- Set up once with `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`. Run tests with `.venv/bin/pytest`. Commit after each task.

## Review Focus

1. Ten messages sent within a second: one is the warning, nine are charged once each, and the person sees one notice, not nine. (Tasks 5 and 7)
2. Discord redelivers a message after a reconnect: it is charged once. (Task 5)
3. The bot is down for longer than 5 minutes mid-round: the old and new rounds don't overlap, so no focus time counts twice. (Task 3)
4. A room is removed, or its channel deleted, mid-round: the timer and penalties stop at once and an old Present button answers politely. (Tasks 3 and 6)
5. A name that is only emoji, very long, or mixes Urdu and English: the image still draws and nothing overlaps. (Task 9)

## Files

| File | Holds |
|---|---|
| `gujjarbot/store.py` (modify) | New tables, net totals, focus totals |
| `gujjarbot/tracker.py` (modify) | `people()` |
| `gujjarbot/focus.py` (create) | Timers and presence rules |
| `gujjarbot/texting.py` (create) | Warning and penalty rules |
| `gujjarbot/focus_discord.py` (create) | Round messages, Present button, removals, notices, `/focus-room` |
| `gujjarbot/images.py`, `gujjarbot/assets/` (create) | Drawing and fonts |
| `gujjarbot/boards.py` (create) | Leaderboard view, `/credibility-points`, `/focus-time`, profile photos |
| `gujjarbot/bot.py`, `render.py` (modify) | Wiring, text boards |
| `deploy/install.sh`, `deploy/LAUNCH.md`, `README.md` (modify) | Update and launch steps |

---

### Task 1: Penalties in the points

**Files:** Modify `gujjarbot/store.py`, `gujjarbot/render.py`. Test `tests/test_store.py`, `tests/test_render.py`.

**Interfaces:**
- Produces: table `texting (message_id INTEGER PRIMARY KEY, guild_id, channel_id, user_id, at, warning, seconds)`, all `INTEGER NOT NULL`, with an index on `(guild_id, user_id, at)`.
- Produces: `Store.add_texting(message_id: int, guild_id: int, channel_id: int, user_id: int, at: int, warning: bool, seconds: int) -> bool`. False if that message was already recorded.
- Produces: `Store.warned(channel_id: int, user_id: int, since: int, until: int) -> bool`, for `since <= at < until`.
- Produces: `Total` gains a last field `penalty_seconds: int = 0`. `seconds` becomes earned minus penalties, never below 0.
- Produces: `Store.balance(guild_id: int, user_id: int, until: int) -> int`, the all-time `seconds` for one person, 0 if none.

`Store.totals` lists everyone who earned or was penalised in the period, including people at 0, ordered as now by `seconds`. Penalties in an excluded channel are left out, like its points. A penalised person who was never in voice has no `members` row, so `add_texting` leaves names alone and the total uses the name "Unknown"; in practice they have no points, so nothing is ever charged.

- [ ] **Step 1: Write the failing tests**

```python
def fine(store, seconds, at=H, user=1, channel=10, message=1, warning=False):
    return store.add_texting(message, GUILD, channel, user, at, warning, seconds)

def test_penalty_comes_off_the_points(store):
    add(store, 0, 2 * H, camera=True)
    assert fine(store, 360)
    t = totals_for(store)[1]
    assert (t.seconds, t.penalty_seconds, t.camera_seconds) == (2 * H - 360, 360, 2 * H)

def test_points_never_go_below_zero(store):
    add(store, 0, 100, camera=True)
    fine(store, 360)
    assert totals_for(store)[1].seconds == 0
    assert store.balance(GUILD, 1, END) == 0

def test_penalty_counts_only_in_its_period(store):
    add(store, 0, H, camera=True)
    fine(store, 360, at=5 * H)
    assert totals_for(store, 0, 2 * H)[1].seconds == H
    assert totals_for(store)[1].seconds == H - 360

def test_penalties_change_the_ranking(store):
    add(store, 0, H + 100, camera=True, user=1)
    add(store, 0, H, camera=True, user=2)
    fine(store, 360, user=1)
    assert [t.user_id for t in store.totals(GUILD, 0, END)] == [2, 1]

def test_excluding_a_room_hides_its_penalties_until_counted_again(store):
    add(store, 0, H, camera=True, channel=10)
    fine(store, 360, channel=99)
    store.exclude(GUILD, 99)
    assert totals_for(store)[1].penalty_seconds == 0
    store.include(GUILD, 99)
    assert totals_for(store)[1].penalty_seconds == 360

def test_a_message_is_recorded_once(store):
    assert fine(store, 360) is True
    assert fine(store, 360) is False

def test_warned_looks_at_one_room_and_day(store):
    fine(store, 0, at=100, warning=True)
    assert store.warned(10, 1, 100, 200)
    assert not store.warned(10, 1, 101, 200)
    assert not store.warned(10, 1, 0, 100)
    assert not store.warned(11, 1, 0, 200)
```

In `test_render.py`: `leaderboard_text` with `Total(1, "Zainab", 14760, 17640, 0, 2880)` contains `4.1 pts` and `texting -0.8`; with no penalties the text is exactly what `test_matches_the_layout_in_the_branding` expects now; `member_text` always has the `texting` column, showing `texting 0` for a period without penalties.

- [ ] **Step 2: Run them and see them fail** with `.venv/bin/pytest tests/test_store.py tests/test_render.py`
- [ ] **Step 3: Implement.** Sum the stretches and the penalties in separate subqueries before joining them, so several penalties can't multiply the hours. In the text boards the texting column goes last, and on the leaderboard only when someone shown has a penalty.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** as `take texting penalties off points`

### Task 2: Focus rooms and focus time in the store

**Files:** Modify `gujjarbot/store.py`. Test `tests/test_focus_store.py`.

**Interfaces:**
- Produces: `@dataclass(frozen=True) FocusRoom(guild_id: int, channel_id: int, focus_minutes: int, break_minutes: int, penalty_seconds: int = 360, presence_limit: int = 3)`
- Produces: `Store.set_focus_room(room)`, `remove_focus_room(channel_id)`, `focus_room(channel_id) -> FocusRoom | None`, `focus_rooms(guild_id: int | None = None) -> list[FocusRoom]` (None means every server).
- Produces: `Store.add_round(guild_id, channel_id, start, end) -> int`, `cut_round(round_id, end)` (never makes a round longer), `in_round(channel_id, at) -> bool` for `start <= at < end`.
- Produces: `@dataclass(frozen=True) FocusTotal(user_id: int, name: str, seconds: int)` and `Store.focus_totals(guild_id, since, until) -> list[FocusTotal]`, ordered like `totals`.
- Produces: `@dataclass(frozen=True) SavedTimer(channel_id: int, guild_id: int, focus: bool, start: int, end: int, round_id: int | None, seen_at: int)` with `save_timer(timer)`, `delete_timer(channel_id)`, `timers() -> list[SavedTimer]`, `timers_seen(now)`.
- Produces: `Store.misses(channel_id) -> dict[int, int]`, `set_misses(channel_id, user_id, count)` (0 deletes the row), `clear_misses(channel_id)`.
- Produces: `Store.round_message(channel_id) -> int | None`, `set_round_message(channel_id, message_id: int | None)`.

A round is stored with its **planned** end when it starts, and cut short if the timer stops. This replaces the spec's suggestion to move the end every minute. Focus time is the overlap with recorded voice time, which never passes the present, so a planned end can't add time early, and `in_round` works for late messages too.

- [ ] **Step 1: Write the failing tests** (`add` is the helper from `test_store.py`; move it to `helpers.py`)

```python
def test_focus_time_needs_no_camera_and_skips_breaks(store):
    for start in (0, 1800):                       # 25 on, 5 off, twice
        store.add_round(GUILD, 10, start, start + 1500)
    add(store, 0, H)                              # voice only
    assert [(t.user_id, t.seconds) for t in store.focus_totals(GUILD, 0, END)] == [(1, 3000)]

def test_a_camera_toggle_does_not_change_focus_time(store):
    store.add_round(GUILD, 10, 0, 1500)
    add(store, 0, 500)
    add(store, 500, 1500, camera=True)
    assert store.focus_totals(GUILD, 0, END)[0].seconds == 1500

def test_only_time_in_the_same_room_counts(store):
    store.add_round(GUILD, 10, 0, 1500)
    add(store, 0, 1500, channel=11)
    assert store.focus_totals(GUILD, 0, END) == []

def test_focus_time_is_split_between_days(store):
    midnight = at("2026-12-28 00:00")
    store.add_round(GUILD, 10, midnight - 600, midnight + 900)
    add(store, midnight - 600, midnight + 900)
    assert store.focus_totals(GUILD, midnight, END)[0].seconds == 900

def test_excluded_rooms_still_count_for_focus_time(store):
    store.add_round(GUILD, 10, 0, 1500)
    add(store, 0, 1500)
    store.exclude(GUILD, 10)
    assert store.focus_totals(GUILD, 0, END)[0].seconds == 1500

def test_cutting_a_round(store):
    row = store.add_round(GUILD, 10, 0, 1500)
    store.cut_round(row, 600)
    store.cut_round(row, 900)
    assert store.in_round(10, 599) and not store.in_round(10, 600)
```

Also a round trip for each of rooms, timers, misses and round messages, including setting a room twice and reopening the file.

- [ ] **Step 2: Run them and see them fail**
- [ ] **Step 3: Implement**, with an index on `focus_rounds (channel_id, end_at)`
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** as `store focus rooms and rounds`

### Task 3: The timer

**Files:** Create `gujjarbot/focus.py`. Modify `gujjarbot/tracker.py`. Test `tests/test_focus.py`, `tests/test_tracker.py`.

**Interfaces:**
- Consumes: Task 2's store methods.
- Produces: `Tracker.people(guild_id: int) -> dict[int, set[int]]`, channel id to the member ids in it now.
- Produces: `@dataclass(frozen=True) PhaseStarted(guild_id: int, channel_id: int, focus: bool, end: int, people: frozenset[int], warned: frozenset[int] = frozenset(), removed: frozenset[int] = frozenset())` and `@dataclass(frozen=True) TimerStopped(guild_id: int, channel_id: int)`; `Event = PhaseStarted | TimerStopped`.
- Produces: `class FocusTimers(store)` with
  - `set_people(guild_id: int, people: dict[int, set[int]], now: int) -> list[Event]`: the whole server's voice state. Channels that aren't focus rooms are ignored, and missing ones are empty. Repeating it changes nothing.
  - `tick(now: int) -> list[Event]`
  - `remove_room(channel_id: int, now: int) -> list[Event]`: also deletes the room from the store.
  - `pause(now: int) -> None`
  - `start_over(people: dict[int, dict[int, set[int]]], now: int, connected: bool = True) -> list[Event]`: by server id. Used at startup and after every reconnect.

Constants: `EMPTY_FOR = 60`, `COMES_BACK_WITHIN = 300`.

Rules the tests don't fully fix:
- Phases follow the planned times, not the tick: the next starts exactly where the last one ended. If several passed, `tick` handles each and returns only the newest `PhaseStarted`, joining the `removed` sets.
- A phase reads the room's settings from the store when it starts.
- While paused, `set_people` and `tick` return `[]` and change nothing.
- `start_over` continues a saved timer if `now - seen_at <= 300` and someone is in the room. Otherwise it cuts the old round at `now`, clears that room's misses, and starts a new round if anyone is there. `tick` calls `store.timers_seen(now)` at most once every 60 seconds, and `pause` calls it too.

- [ ] **Step 1: Write the failing tests** (`room()` saves a 25/5 `FocusRoom` for channel 10; `T = 1_000_000`)

```python
def test_first_person_starts_focus_and_late_joiner_changes_nothing(store):
    room(store); timers = FocusTimers(store)
    assert timers.set_people(G, {10: {1}}, T) == [PhaseStarted(G, 10, True, T + 1500, frozenset({1}))]
    assert timers.set_people(G, {10: {1, 2}}, T + 60) == []
    assert timers.tick(T + 1499) == []
    [event] = timers.tick(T + 1503)              # a late tick keeps the planned times
    assert (event.focus, event.end, event.people) == (False, T + 1800, frozenset({1, 2}))
    assert timers.tick(T + 1800)[0].end == T + 3300

def test_a_short_dropout_keeps_the_timer(store):
    room(store); timers = FocusTimers(store)
    timers.set_people(G, {10: {1}}, T)
    timers.set_people(G, {}, T + 100)
    assert timers.tick(T + 159) == []
    assert timers.set_people(G, {10: {1}}, T + 159) == []
    assert timers.tick(T + 1500)[0].focus is False

def test_an_empty_room_stops_and_the_next_person_starts_fresh(store):
    room(store); timers = FocusTimers(store)
    timers.set_people(G, {10: {1}}, T)
    timers.set_people(G, {}, T + 100)
    assert timers.tick(T + 160) == [TimerStopped(G, 10)]
    assert not store.in_round(10, T + 200)
    assert timers.set_people(G, {10: {2}}, T + 500)[0].end == T + 2000

def test_two_rooms_run_separately(store): ...        # 25/5 and 50/10, joined 60 seconds apart; each keeps its own ends
def test_new_times_apply_from_the_next_round(store): ...  # change to 50/10 mid-focus: end stays T+1500, next focus lasts 3000
def test_removing_a_room_mid_round(store): ...       # returns [TimerStopped], in_round is False from now, focus_room is None, tick gives []

def test_a_quick_restart_carries_on(store):
    room(store); FocusTimers(store).set_people(G, {10: {1}}, T)
    again = FocusTimers(store)
    assert again.start_over({G: {10: {1}}}, T + 200) == []
    assert again.tick(T + 1500)[0].focus is False

def test_a_long_outage_starts_a_new_round_without_overlap(store):
    room(store); FocusTimers(store).set_people(G, {10: {1}}, T)
    [event] = FocusTimers(store).start_over({G: {10: {1}}}, T + 301)
    assert event.end == T + 1801
    add(store, T + 301, T + 1801, guild=G)
    assert store.focus_totals(G, 0, END)[0].seconds == 1500

def test_nothing_happens_while_disconnected(store): ...   # pause, tick past the end gives []; start_over(connected=False) also gives [], and the next start_over resumes
def test_tracker_people(store): ...                  # two in one channel, one in another, one left; other servers absent
```

Write the bodies marked `...` to assert exactly what their comments say.

- [ ] **Step 2: Run them and see them fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** as `add focus timers`

### Task 4: The presence check

**Files:** Modify `gujjarbot/focus.py`. Test `tests/test_presence.py`.

**Interfaces:**
- Consumes: `FocusTimers`, `PhaseStarted`, and `Store.misses`, `set_misses`, `clear_misses`.
- Produces: `FocusTimers.present(channel_id: int, user_id: int) -> bool`. True if a focus round is running and the person is in the room. It clears their misses.
- Produces: `warned` and `removed` filled in on `PhaseStarted`. When a break starts, `warned` holds people whose misses just reached `limit - 1`, and `removed` those who reached `limit`. When focus starts, `warned` holds people in the room with at least `limit - 1` misses.

A round is skipped, with nobody marked, if the limit is 0, if `pause` or `start_over` happened during it, or if `tick` started it more than 5 seconds late. Someone counts as there for the whole round if they were in the room at its start and in every `set_people` until its end.

- [ ] **Step 1: Write the failing tests.** `play(timers, rounds, press=())` runs 25/5 rounds with person 1 in the room, pressing in the round numbers given, and returns the break events.

```python
def test_warned_after_two_and_removed_after_three(store):
    first, second, third = play(timers, 3)
    assert (first.warned, first.removed) == (set(), set())
    assert (second.warned, second.removed) == ({1}, set())
    assert (third.warned, third.removed) == (set(), {1})
    assert store.misses(10) == {}

def test_pressing_clears_missed_rounds(store):
    breaks = play(timers, 3, press={2})
    assert all(not b.warned and not b.removed for b in breaks)
    assert store.misses(10) == {1: 1}
```

Then one test each, asserting the result named:
- The focus event after a warning repeats it in `warned`.
- A person who joins one second after the start isn't marked; one who leaves for a second and returns isn't marked, but earlier misses stay.
- `present` is False during a break, for someone not in the room, and for a room with no timer.
- A limit of 0 never marks anyone. A limit of 2 warns after the first miss and removes after the second.
- A `pause` and `start_over` inside a round marks nobody for it, and earlier misses survive a new `FocusTimers`.
- The timer stopping clears the room's misses.

- [ ] **Step 2: Run them and see them fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** as `add presence check`

### Task 5: Warnings and penalties

**Files:** Create `gujjarbot/texting.py`. Test `tests/test_texting.py`.

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces: `@dataclass(frozen=True) Warned(penalty_seconds: int)`, `@dataclass(frozen=True) Charged(seconds: int, left: int)`.
- Produces: `judge(store: Store, guild_id: int, channel_id: int, user_id: int, message_id: int, sent_at: int, now: int) -> Warned | Charged | None`. The caller saves the tracker first, so points still being earned are included.

None means free: not a focus room, room excluded, penalty 0, not in a focus round at `sent_at`, or a message already recorded. At zero points it returns `Charged(0, 0)`, recorded with 0 seconds.

- [ ] **Step 1: Write the failing tests** (one focus round from `T` to `T + 1500`, `earn(store, seconds)` giving person 1 that much camera time, and `send(n)` calling `judge` for message `n` from person 1 at `T + n`)

```python
def test_first_message_warns_then_each_costs_a_tenth(store):
    earn(store, 3600)
    results = [judge(store, G, 10, 1, n, T + n, T + n) for n in range(1, 11)]
    assert results[0] == Warned(360)
    assert results[1] == Charged(360, 3240)
    assert results[9] == Charged(360, 360)

def test_it_stops_at_zero(store):
    earn(store, 180)                                      # 0.05 points
    send(1)
    assert send(2) == Charged(180, 0)
    assert send(3) == Charged(0, 0)
    earn(store, 3600)                                     # nothing is owed
    assert store.balance(G, 1, END) == 3600

def test_a_redelivered_message_is_charged_once(store):
    earn(store, 3600); send(1); send(2)
    assert send(2) is None
    assert store.balance(G, 1, END) == 3240
```

Then: a message at `T - 1` or `T + 1500` is None, and one sent at `T + 1499` but handled at `T + 1600` counts; a second room gives its own warning and its own penalty; the warning comes back after midnight in Karachi; an excluded room and a penalty of 0 give None; a changed penalty applies to the next message.

- [ ] **Step 2: Run them and see them fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** as `add texting penalties`

### Task 6: Timers in Discord

**Files:** Create `gujjarbot/focus_discord.py`. Modify `gujjarbot/bot.py`. Test `tests/test_focus_discord.py`, `tests/test_bot.py`.

**Interfaces:**
- Consumes: Tasks 3 and 4.
- Produces: `GujjarBot.timers: FocusTimers` and `GujjarBot.rooms: Rooms`.
- Produces: `class Rooms(bot)` with `async handle(events: list[Event])`, `sync(guild_id: int)` (feeds `tracker.people` to the timers and handles the result in a background task) and `async settle()` (waits for background tasks; used by tests and `close`).
- Produces: `round_text(event: PhaseStarted, room: FocusRoom, penalised: bool) -> str`, and `class PresentView(discord.ui.View)` with `timeout=None` and `custom_id="focus-present"`.

Wiring in `bot.py`: `sync` runs at the end of `on_voice_state_update`, `on_guild_available`, `on_guild_unavailable` and `on_guild_remove`. `on_ready` and `on_resumed` call `timers.start_over`, after the tracker's own call. `on_disconnect` calls `timers.pause`. A new `on_guild_channel_delete` calls `timers.remove_room`. A one-second `tasks.loop` calls `tick`, catching and logging errors like `_save` does. `setup_hook` registers `PresentView`.

Exact copy (`<t:…>` are Discord timestamps, so everyone sees their own time zone):

```
**Focus** until <t:END:t> (<t:END:R>). <@1> <@2>
No texting: each message costs 0.1 points after one warning.
Press **Present** once before the round ends.
<@1>, you've missed 2 rounds in a row. Miss this one and you'll be removed from the channel.

**Break** until <t:END:t> (<t:END:R>). <@1> <@2>
<@1>, you didn't press Present. Miss the next focus round too and you'll be removed from the channel.
<@3> was removed for missing 3 rounds in a row. You can rejoin any time.
```

The texting line shows only if the room has a penalty and isn't excluded. The Present line and button show only if the limit isn't 0. Without **Move Members**, the last line reads `<@3> missed 3 rounds in a row.` and nobody is moved. At most 50 people are mentioned, then `and N more`.

- [ ] **Step 1: Write the failing tests**
  - Joining a room sends one focus message to that channel, with `allowed_mentions` limited to users. The next phase deletes it and sends the break message.
  - `TimerStopped` deletes the round message and sends nothing.
  - A removed person still in that room gets `move_to(None)`. One who has already moved to another channel doesn't.
  - Without `move_members` permission nobody is moved, and the text matches the copy above.
  - A failed send, delete or move (`discord.HTTPException`) is logged, and the next phase still goes out.
  - Pressing Present answers `You're marked present.` During a break, for someone outside the room, or after the room was removed, it answers `There's no focus round to mark right now.` or `Join the voice channel first.`
  - Deleting the channel stops the timer.
  - `test_only_needed_intents` stays unchanged in this task.
- [ ] **Step 2: Run them and see them fail**
- [ ] **Step 3: Implement.** Use one `asyncio.Lock` per channel, so a slow send can't put messages out of order. Keep the message id with `store.set_round_message`, so a restarted bot can still delete it. Look a person up with `get_member`, then `fetch_member`.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** as `run focus rooms in Discord`

### Task 7: Texting in Discord

**Files:** Modify `gujjarbot/focus_discord.py`, `gujjarbot/bot.py`. Test `tests/test_focus_discord.py`, `tests/test_bot.py`.

**Interfaces:**
- Consumes: `judge`, `Warned`, `Charged`.
- Produces: `GujjarBot.on_message(message)` and `class Notices` with `show(channel, user_id: int, text: str)`.

`on_message` returns early for messages outside a server, from bots or webhooks, and of any type except `default` and `reply`. It saves the tracker, then calls `judge` with `int(message.created_at.timestamp())`. The client is created with `max_messages=None`, so no messages are kept in memory.

Exact copy:

```
<@1>, no texting during focus. This is your one warning today. From now on each message costs 0.1 points.
<@1>, that cost 0.1 points. You have 4.3 left.
<@1>, you're at 0 points. Please stop texting until the break.
```

- [ ] **Step 1: Write the failing tests**
  - A message in focus sends the warning, which is never deleted. The next shows the penalty notice.
  - Ten messages at once: nine `Charged` rows are stored and one notice is sent, ending on the last amount.
  - The notice is deleted 30 seconds after the last message, not the first (use a patched delay of 0.05 seconds).
  - Messages from bots and webhooks, pins, joins and direct messages do nothing.
  - A failed notice leaves the penalty in place.
  - Privacy: `on_message` works with a message object that raises if `content` is read.
  - `test_only_needed_intents` now expects `{"guilds", "voice_states", "guild_messages"}`.
- [ ] **Step 2: Run them and see them fail**
- [ ] **Step 3: Implement `Notices`** with one background task per channel and person. It sends the text, edits it at most every 2 seconds if it changed, and deletes it once 30 seconds pass without a new one.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** as `warn and charge for texting during focus`

### Task 8: `/focus-room`

**Files:** Modify `gujjarbot/focus_discord.py`, `gujjarbot/bot.py`. Test `tests/test_focus_room_command.py`.

**Interfaces:**
- Consumes: `Store.set_focus_room`, `FocusTimers.remove_room`, `Rooms.sync`.
- Produces: `add_focus_commands(bot)`, called from `GujjarBot.__init__`.

Options: `action` (`Set up`, `Remove`, `Show list`), `channel` (voice channels only), `focus` 1 to 180, `break` 1 to 60 (use `app_commands.rename`), `penalty` 0 to 1, `presence_limit` 0 to 10. It has the same guild-only and Manage Server settings as `/credibility-channels`. An option left out keeps the room's current value, or the default for a new room.

- [ ] **Step 1: Write the failing tests**
  - Setting up with 25 and 5 stores penalty 360 and limit 3. Sending only `penalty=0.5` later changes just that, to 1800.
  - A new room without focus or break minutes is refused: `Choose the focus and break minutes too.`
  - `penalty=0.25` is refused: `Use steps of 0.1 for the penalty.` `presence_limit=1` is refused: `Use 0 to turn the presence check off, or 2 to 10.`
  - The AFK channel is refused, and nothing is stored for any refusal.
  - The reply names each missing permission out of View Channel, Connect, Send Messages, and Move Members if the limit isn't 0. The room is still saved.
  - Setting up a room with people in it starts focus. Removing it stops the timer.
  - `Show list` gives each room's times, penalty and limit, and stays under 2,000 characters with 300 rooms.
- [ ] **Step 2: Run them and see them fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** as `add focus-room command`

### Task 9: Drawing the boards

**Files:** Create `gujjarbot/images.py`, `gujjarbot/assets/`. Modify `requirements.txt` (`pillow==13.0.0`). Test `tests/test_images.py`.

**Interfaces:**
- Produces: `@dataclass(frozen=True) Row(rank: int | None, name: str, value: str, note: str = "", photo: bytes | None = None)`
- Produces: `@dataclass(frozen=True) Board(title: str, subtitle: str, rows: tuple[Row, ...], viewer: Row)`, with up to 10 rows. A `rank` of None means the viewer has nothing yet.
- Produces: `draw(board: Board) -> bytes` (PNG) and `shown_name(name: str) -> str`.

Fonts, from `https://raw.githubusercontent.com/google/fonts/main/ofl/`: `lalezar/Lalezar-Regular.ttf`, `hankengrotesk/HankenGrotesk[wght].ttf` and `notonaskharabic/NotoNaskhArabic[wght].ttf`, each with its folder's `OFL.txt` saved as `<font>-OFL.txt`. Checked on 2026-12-27: all three download, and Noto Naskh Arabic covers both Urdu and English letters.

Layout, at 1600 pixels wide, matches the approved mockups: title and subtitle top left, stripes top right, a podium ordered 2, 1, 3 with blocks in mint, marigold and rani, one line per rank 4 to 10 with the note in pink before the value, and the viewer in a full-width rani band.

- [ ] **Step 1: Write the failing tests**
  - `draw` returns a PNG 1600 pixels wide for 0, 1, 2, 3 and 10 rows, with and without photos.
  - Broken photo bytes give the same image as no photo.
  - `shown_name("🔥Ali🔥") == "Ali"`, and `shown_name("🔥🔥") == "Member"`. An Urdu name and a mixed Urdu and English name come back unchanged.
  - A 32-character name of `W`s is shortened with `…`, and the pixels in the value column match those of a board with a short name.
  - `features.check("raqm")` and `features.check("fribidi")` are True, so Urdu letters join.
- [ ] **Step 2: Run them and see them fail**
- [ ] **Step 3: Implement.** A name with any Arabic-script letter is drawn whole in Noto Naskh Arabic, right to left, and others in Hanken Grotesk. Drop a character if its font draws it the same as a missing glyph. Clip photos to a circle.
- [ ] **Step 4: Run the tests, then draw both mockup boards** with one Urdu name and one missing photo, and compare them by eye with the mockups.
- [ ] **Step 5: Commit** as `draw leaderboard images`

### Task 10: Image leaderboards

**Files:** Create `gujjarbot/boards.py`. Modify `gujjarbot/bot.py` (move `LeaderboardView`, `PeriodButton`, `make_embed` and `/credibility-points` out), `gujjarbot/render.py`. Test `tests/test_boards.py`, `tests/test_bot.py`.

**Interfaces:**
- Consumes: `draw`, `Board`, `Row`, `Store.focus_totals`, `Total.penalty_seconds`.
- Produces: `add_board_commands(bot)`, `class Photos` with `async get(guild, user_id: int) -> bytes | None`.
- Produces: `render.focus_text(totals: list[FocusTotal], viewer_id, viewer_name) -> str` and `render.focus_member_text(user_id, by_period) -> str`.
- Produces: `GujjarBot.focus_totals(guild_id, period) -> list[FocusTotal]`, saving the tracker first like `totals`.

Values: points as `14.0`, focus time as `18h 20m`, notes as `−0.3 texting`. Titles are `Credibility Points` and `Focus Time`. Subtitles are the period, then `, penalties already taken off` or `, time in focus rooms`. An empty focus board says `No focus time yet. Join a focus room, and the first spot is yours.`

- [ ] **Step 1: Write the failing tests**
  - Both commands defer first, then send one PNG with the four period buttons, opening on This week. The file has alt text listing the top three.
  - A button press swaps the image and moves the highlight.
  - Without `attach_files` in `interaction.app_permissions`, or if `draw` raises, the text board is sent with the same buttons. The failure is logged.
  - An empty board sends the text, not an image.
  - The viewer's band shows their rank, or `no points yet` or `no focus time yet`.
  - `/focus-time member` lists all four periods as text.
  - A photo that fails or takes over 3 seconds gives None, and the board still goes out. A second request within a day doesn't download it again.
  - Only the person who ran the command can use the buttons, and the refusal names that command.
  - Update the existing leaderboard tests in `test_bot.py` for the deferred reply. Keep what each one proves.
- [ ] **Step 2: Run them and see them fail**
- [ ] **Step 3: Implement.** Draw with `asyncio.to_thread`. Load photos together, and keep at most 500 for a day.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** as `show leaderboards as images`

### Task 11: Update and launch steps

**Files:** Modify `deploy/install.sh`, `deploy/LAUNCH.md`, `README.md`.

- [ ] **Step 1: Update `install.sh`.** Add `libfribidi0` to the apt packages, because Pillow loads it from the system to join Urdu letters. If the database exists, run `deploy/backup.sh` before anything is replaced.
- [ ] **Step 2: Check it** with `bash -n deploy/install.sh`. Expected: no output.
- [ ] **Step 3: Update the README**: the commands table, the penalty and presence rules in plain words, what's stored now, that message text is never read, and the invite permissions (View Channels, Send Messages, Embed Links, Attach Files, Connect, Move Members).
- [ ] **Step 4: Add "Update to v2" to `LAUNCH.md`**:
  1. Merge, then run the update command on the server.
  2. Switch on **Attach Files** and **Move Members** in the bot's role.
  3. In the private test server, set up a room with 2 minutes of focus and 1 of break, and a second room with different settings. Check each item under "Done when" in the spec with two real accounts.
  4. Restart the bot mid-round and check that the timer carries on.
  5. Tell members about penalties, the Present button and what's recorded.
  6. Set up the study server's rooms.
- [ ] **Step 5: Run the full suite, then commit** as `add v2 launch steps`

The server update and anything in the study server happen only with the owner's yes at that moment.
