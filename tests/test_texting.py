from dataclasses import replace

import pytest

from gujjarbot.store import FocusRoom
from gujjarbot.texting import Charged, Warned, judge
from helpers import END, add, at

G = 1
T = 1_000_000


@pytest.fixture(autouse=True)
def running_round(store):
    store.set_focus_room(FocusRoom(G, 10, 25, 5))
    store.add_round(G, 10, T, T + 1500)


@pytest.fixture
def send(store):
    def send(n, sent_at=None, now=None, channel=10):
        sent_at = T + n if sent_at is None else sent_at
        return judge(store, G, channel, 1, n, sent_at, now or sent_at)

    return send


def earn(store, seconds):
    add(store, 0, seconds, camera=True)


def test_first_message_warns_then_each_costs_a_tenth(store, send):
    earn(store, 3600)
    results = [send(n) for n in range(1, 11)]
    assert results[0] == Warned(360)
    assert results[1] == Charged(360, 3240)
    assert results[9] == Charged(360, 360)


def test_it_stops_at_zero(store, send):
    earn(store, 180)  # 0.05 points
    assert send(1) == Warned(360)
    assert send(2) == Charged(180, 0)
    assert send(3) == Charged(0, 0)
    earn(store, 3600)  # nothing is owed
    assert store.balance(G, 1, END) == 3600


def test_a_redelivered_message_is_charged_once(store, send):
    earn(store, 3600)
    assert send(1) == Warned(360)
    assert send(1) is None
    assert send(2) == Charged(360, 3240)
    assert send(2) is None
    assert store.balance(G, 1, END) == 3240


def test_only_the_time_it_was_sent_matters(store, send):
    assert send(1, T - 1) is None
    assert send(2, T + 1500) is None
    assert send(3, T + 1499, now=T + 1600) == Warned(360)


def test_each_room_has_its_own_warning_and_penalty(store, send):
    earn(store, 36000)
    store.set_focus_room(FocusRoom(G, 11, 25, 5, penalty_seconds=1800))
    store.add_round(G, 11, T, T + 1500)
    assert send(1) == Warned(360)
    assert send(2, channel=11) == Warned(1800)
    assert send(3, channel=11) == Charged(1800, 34200)


def test_the_warning_comes_back_after_midnight_in_karachi(store, send):
    midnight = at("2026-12-28 00:00")
    store.add_round(G, 10, midnight - 600, midnight + 900)
    earn(store, 3600)
    assert send(1, midnight - 2) == Warned(360)
    assert send(2, midnight - 1) == Charged(360, 3240)
    assert send(3, midnight) == Warned(360)


def test_a_late_message_from_yesterday_does_not_use_up_todays_warning(store, send):
    midnight = at("2026-12-28 00:00")
    store.add_round(G, 10, midnight - 600, midnight + 900)
    assert send(1, midnight - 1, now=midnight + 5) == Warned(360)
    assert send(2, midnight + 6) == Warned(360)


def test_channels_without_a_penalty_are_free(store, send):
    assert send(1, channel=99) is None
    store.set_focus_room(FocusRoom(G, 10, 25, 5, penalty_seconds=0))
    assert send(2) is None


def test_an_excluded_room_is_free(store, send):
    store.exclude(G, 10)
    assert send(1) is None


def test_a_changed_penalty_applies_at_once(store, send):
    earn(store, 36000)
    send(1)
    store.set_focus_room(replace(store.focus_room(10), penalty_seconds=720))
    assert send(2) == Charged(720, 35280)


def test_a_server_clock_running_behind_does_not_overcharge(store, send):
    earn(store, 400)
    send(1, T + 50, now=T + 40)
    assert send(2, T + 50, now=T + 40) == Charged(360, 40)
    assert send(3, T + 50, now=T + 40) == Charged(40, 0)
