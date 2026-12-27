import pytest

from gujjarbot.focus import FocusTimers, PhaseStarted, TimerStopped
from gujjarbot.store import FocusRoom
from helpers import END, add

G = 1
T = 1_000_000


def room(store, channel=10, focus=25, pause=5, **kwargs):
    store.set_focus_room(FocusRoom(G, channel, focus, pause, **kwargs))


@pytest.fixture
def timers(store):
    room(store)
    timers = FocusTimers(store)
    timers.start_over({}, T)
    return timers


def test_first_person_starts_focus_and_late_joiner_changes_nothing(timers):
    assert timers.set_people(G, {10: {1}}, T) == [PhaseStarted(G, 10, True, T + 1500, frozenset({1}))]
    assert timers.set_people(G, {10: {1, 2}}, T + 60) == []
    assert timers.tick(T + 1499) == []
    [event] = timers.tick(T + 1503)  # a late tick keeps the planned times
    assert (event.focus, event.end, event.people) == (False, T + 1800, frozenset({1, 2}))
    [event] = timers.tick(T + 1800)
    assert (event.focus, event.end) == (True, T + 3300)


def test_channels_that_are_not_focus_rooms_are_ignored(timers):
    assert timers.set_people(G, {11: {1}}, T) == []


def test_a_short_dropout_keeps_the_timer(timers):
    timers.set_people(G, {10: {1}}, T)
    timers.set_people(G, {}, T + 100)
    assert timers.tick(T + 159) == []
    assert timers.set_people(G, {10: {1}}, T + 159) == []
    assert timers.tick(T + 1500)[0].focus is False


def test_an_empty_room_stops_and_the_next_person_starts_fresh(store, timers):
    timers.set_people(G, {10: {1}}, T)
    timers.set_people(G, {}, T + 100)
    timers.set_people(G, {}, T + 150)  # hearing it again doesn't restart the wait
    assert timers.tick(T + 160) == [TimerStopped(G, 10)]
    assert not store.in_round(10, T + 200)
    assert store.timers() == []
    assert timers.set_people(G, {10: {2}}, T + 500)[0].end == T + 2000


def test_two_rooms_run_separately(store, timers):
    room(store, 11, 50, 10)
    assert timers.set_people(G, {10: {1}}, T)[0].end == T + 1500
    assert timers.set_people(G, {10: {1}, 11: {2}}, T + 60) == [
        PhaseStarted(G, 11, True, T + 3060, frozenset({2}))
    ]
    assert [e.channel_id for e in timers.tick(T + 1500)] == [10]
    [event] = [e for e in timers.tick(T + 3060) if e.channel_id == 11]
    assert (event.focus, event.end) == (False, T + 3660)


def test_new_times_apply_from_the_next_round(store, timers):
    timers.set_people(G, {10: {1}}, T)
    room(store, 10, 50, 10)
    assert timers.set_people(G, {10: {1}}, T + 5) == []
    assert timers.tick(T + 1499) == []
    assert timers.tick(T + 1500)[0].end == T + 2100
    assert timers.tick(T + 2100)[0].end == T + 5100


def test_a_very_late_tick_reports_only_the_newest_phase(store, timers):
    timers.set_people(G, {10: {1}}, T)
    [event] = timers.tick(T + 1800 + 1500 + 10)
    assert (event.focus, event.end) == (False, T + 3600)
    assert store.in_round(10, T + 1900)


def test_removing_a_room_mid_round(store, timers):
    timers.set_people(G, {10: {1}}, T)
    assert timers.remove_room(10, T + 100) == [TimerStopped(G, 10)]
    assert store.focus_room(10) is None
    assert store.in_round(10, T + 99) and not store.in_round(10, T + 100)
    assert timers.set_people(G, {10: {1}}, T + 101) == []
    assert timers.tick(T + 1500) == []
    assert timers.remove_room(10, T + 1600) == []


def test_a_quick_restart_carries_on(store, timers):
    timers.set_people(G, {10: {1}}, T)
    again = FocusTimers(store)
    assert again.start_over({G: {10: {1}}}, T + 200) == []
    assert again.tick(T + 1500)[0].focus is False


def test_running_for_a_while_keeps_the_restart_window_fresh(store, timers):
    timers.set_people(G, {10: {1}}, T)
    for second in range(0, 1000, 10):
        timers.tick(T + second)
    assert FocusTimers(store).start_over({G: {10: {1}}}, T + 1200) == []


def test_a_long_outage_starts_a_new_round_without_overlap(store, timers):
    timers.set_people(G, {10: {1}}, T)
    [event] = FocusTimers(store).start_over({G: {10: {1}}}, T + 301)
    assert event.end == T + 1801
    add(store, T + 301, T + 1801)
    assert store.focus_totals(G, 0, END)[0].seconds == 1500


def test_coming_back_to_an_empty_room_waits_a_minute_then_stops(store, timers):
    timers.set_people(G, {10: {1}}, T)
    again = FocusTimers(store)
    assert again.start_over({}, T + 100) == []
    assert again.tick(T + 159) == []
    assert again.tick(T + 160) == [TimerStopped(G, 10)]
    assert not store.in_round(10, T + 160)


def test_dropping_out_during_a_reconnect_keeps_the_round(timers):
    timers.set_people(G, {10: {1}}, T)
    timers.pause(T + 100)
    timers.start_over({}, T + 105)
    assert timers.set_people(G, {10: {1}}, T + 115) == []
    assert timers.tick(T + 1500)[0].end == T + 1800


def test_a_long_outage_ending_in_an_empty_room_stops_the_timer(store, timers):
    timers.set_people(G, {10: {1}}, T)
    assert FocusTimers(store).start_over({}, T + 301) == [TimerStopped(G, 10)]
    assert not store.in_round(10, T + 301)


def test_nothing_runs_before_the_bot_is_ready(store, timers):
    timers.set_people(G, {10: {1}}, T)
    again = FocusTimers(store)
    assert again.tick(T + 200) == [] and again.set_people(G, {10: {1}}, T + 200) == []
    assert store.timers()[0].seen_at == T


def test_people_already_in_a_room_at_startup_start_focus(timers):
    [event] = timers.start_over({G: {10: {1, 2}}}, T)
    assert event == PhaseStarted(G, 10, True, T + 1500, frozenset({1, 2}))


def test_nothing_happens_while_disconnected(timers):
    timers.set_people(G, {10: {1}}, T)
    timers.pause(T + 1400)
    assert timers.set_people(G, {}, T + 1410) == []
    assert timers.tick(T + 1501) == []
    assert timers.start_over({G: {10: {1}}}, T + 1510, connected=False) == []
    assert timers.tick(T + 1511) == []
    assert timers.start_over({G: {10: {1}}}, T + 1520) == []
    assert timers.tick(T + 1521)[0].end == T + 1800
