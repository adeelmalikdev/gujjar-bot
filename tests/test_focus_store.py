import time

from gujjarbot.store import FocusRoom, SavedTimer, Store
from helpers import END, GUILD, H, add, at


def test_focus_time_needs_no_camera_and_skips_breaks(store):
    for start in (0, 1800):  # 25 on, 5 off, twice
        store.add_round(GUILD, 10, start, start + 1500)
    add(store, 0, H)  # voice only
    assert [(t.user_id, t.name, t.seconds) for t in store.focus_totals(GUILD, 0, END)] == [(1, "user1", 3000)]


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


def test_a_running_round_adds_nothing_early(store):
    store.add_round(GUILD, 10, 0, 1500)
    add(store, 0, 600)
    assert store.focus_totals(GUILD, 0, 600)[0].seconds == 600


def test_excluded_rooms_still_count_for_focus_time(store):
    store.add_round(GUILD, 10, 0, 1500)
    add(store, 0, 1500)
    store.exclude(GUILD, 10)
    assert store.focus_totals(GUILD, 0, END)[0].seconds == 1500


def test_focus_totals_are_ranked_and_kept_to_one_server(store):
    store.add_round(GUILD, 10, 0, 1500)
    store.add_round(2, 20, 0, 1500)
    add(store, 0, 500, user=1)
    add(store, 0, 900, user=2)
    add(store, 0, 1500, user=3, channel=20, guild=2)
    assert [t.user_id for t in store.focus_totals(GUILD, 0, END)] == [2, 1]


def test_cutting_a_round(store):
    row = store.add_round(GUILD, 10, 0, 1500)
    store.cut_round(row, 600)
    store.cut_round(row, 900)
    assert store.in_round(10, 599) and not store.in_round(10, 600)
    assert not store.in_round(10, -1) and not store.in_round(11, 100)


def test_rooms_are_saved_changed_and_removed(store):
    first, second = FocusRoom(GUILD, 10, 25, 5), FocusRoom(2, 20, 50, 10, 1800, 0)
    assert (first.penalty_seconds, first.presence_limit) == (360, 3)
    store.set_focus_room(first)
    store.set_focus_room(second)
    assert store.focus_room(10) == first and store.focus_room(99) is None
    assert store.focus_rooms() == [first, second] and store.focus_rooms(2) == [second]
    changed = FocusRoom(GUILD, 10, 30, 6, 720, 4)
    store.set_focus_room(changed)
    assert store.focus_rooms(GUILD) == [changed]
    store.remove_focus_room(10)
    assert store.focus_rooms(GUILD) == []


def test_timers_survive_reopening(tmp_path):
    path = str(tmp_path / "keep.db")
    first = Store(path)
    timer = SavedTimer(10, GUILD, True, 100, 1600, 7, 100)
    pause = SavedTimer(11, GUILD, False, 100, 400, None, 100)
    first.save_timer(SavedTimer(10, GUILD, False, 1, 2, None, 3))
    first.save_timer(timer)
    first.save_timer(pause)
    first.close()
    second = Store(path)
    assert second.timers() == [timer, pause]
    second.timers_seen(160)
    assert [t.seen_at for t in second.timers()] == [160, 160]
    second.delete_timer(10)
    assert [t.channel_id for t in second.timers()] == [11]
    second.close()


def test_missed_rounds(store):
    store.set_misses(10, 1, 1)
    store.set_misses(10, 1, 2)
    store.set_misses(10, 2, 1)
    store.set_misses(11, 1, 1)
    assert store.misses(10) == {1: 2, 2: 1}
    store.set_misses(10, 1, 0)
    assert store.misses(10) == {2: 1}
    store.clear_misses(10)
    assert store.misses(10) == {} and store.misses(11) == {1: 1}


def test_round_messages(store):
    assert store.round_message(10) is None
    store.set_round_message(10, 555)
    store.set_round_message(10, 556)
    assert store.round_message(10) == 556
    store.set_round_message(10, None)
    assert store.round_message(10) is None


def test_a_year_of_history_adds_up_quickly(store):
    # 2 rooms open 16 hours a day, and 40 people with 6 sessions a day.
    rounds, stretches = [], []
    for day in range(365):
        for room in (10, 11):
            rounds += [(GUILD, room, t, t + 1500) for t in range(day * 86400, day * 86400 + 16 * H, 1800)]
        for user in range(40):
            for part in range(6):
                start = day * 86400 + part * 9000 + user * 60
                stretches.append((GUILD, user, 10 + user % 2, start, start + H, 1, 0))
    with store._db:
        store._db.executemany(
            "INSERT INTO focus_rounds (guild_id, channel_id, start_at, end_at) VALUES (?, ?, ?, ?)", rounds
        )
        store._db.executemany(
            "INSERT INTO stretches (guild_id, user_id, channel_id, start_at, end_at, camera, screen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            stretches,
        )
        store._db.executemany("INSERT INTO members VALUES (?, ?, ?)", [(GUILD, u, f"user{u}") for u in range(40)])
    began = time.perf_counter()
    totals = store.focus_totals(GUILD, 0, END)
    assert time.perf_counter() - began < 3  # about a tenth of this on a normal computer
    assert len(totals) == 40
    assert all(t.seconds == 365 * 6 * 3000 for t in totals)
