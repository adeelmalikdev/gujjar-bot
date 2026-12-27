import pytest

from gujjarbot.focus import FocusTimers, PhaseStarted
from gujjarbot.store import FocusRoom

G = 1
T = 1_000_000
CYCLE = 1800


class Asking(FocusTimers):
    """Timers whose Present button always gets posted."""

    def _posted(self, events):
        for event in events:
            if isinstance(event, PhaseStarted) and event.focus:
                self.asked(event.channel_id, event.end)
        return events

    def set_people(self, *args):
        return self._posted(super().set_people(*args))

    def tick(self, now):
        return self._posted(super().tick(now))


def room(store, limit=3):
    store.set_focus_room(FocusRoom(G, 10, 25, 5, presence_limit=limit))


@pytest.fixture
def timers(store):
    room(store)
    timers = Asking(store)
    timers.start_over({}, T)
    return timers


def play(timers, rounds, press=()):
    """Run whole 25/5 rounds with person 1 in the room. Returns the break events."""
    timers.set_people(G, {10: {1}}, T)
    breaks = []
    for number in range(1, rounds + 1):
        start = T + (number - 1) * CYCLE
        if number > 1:
            timers.tick(start)
        if number in press:
            assert timers.present(10, 1)
        breaks += timers.tick(start + 1500)
    return breaks


def test_warned_after_two_and_removed_after_three(store, timers):
    first, second, third = play(timers, 3)
    assert (first.warned, first.removed) == (set(), set())
    assert (second.warned, second.removed) == ({1}, set())
    assert (third.warned, third.removed) == (set(), {1})
    assert store.misses(10) == {}


def test_pressing_clears_missed_rounds(store, timers):
    breaks = play(timers, 3, press={2})
    assert all(not b.warned and not b.removed for b in breaks)
    assert store.misses(10) == {1: 1}


def test_the_next_focus_round_repeats_the_warning(timers):
    play(timers, 2)
    [focus] = timers.tick(T + 2 * CYCLE)
    assert focus.focus and focus.warned == {1} and not focus.removed


def test_late_joiners_are_not_marked(store, timers):
    timers.set_people(G, {10: {1}}, T)
    timers.set_people(G, {10: {1, 2}}, T + 1)
    timers.tick(T + 1500)
    assert store.misses(10) == {1: 1}


def test_leaving_for_a_second_skips_the_round_but_keeps_earlier_misses(store, timers):
    play(timers, 1)
    timers.set_people(G, {10: {1, 2}}, T + 1600)
    timers.tick(T + CYCLE)
    timers.set_people(G, {10: {2}}, T + CYCLE + 100)
    timers.set_people(G, {10: {1, 2}}, T + CYCLE + 101)
    timers.tick(T + CYCLE + 1500)
    assert store.misses(10) == {1: 1, 2: 1}


def test_present_needs_a_running_focus_round_and_the_person_in_the_room(timers):
    assert not timers.present(10, 1)
    timers.set_people(G, {10: {1}}, T)
    assert timers.present(10, 1)
    assert not timers.present(10, 2)
    timers.tick(T + 1500)
    assert not timers.present(10, 1)


def test_a_late_joiner_can_press_and_clear_earlier_misses(store, timers):
    play(timers, 1)
    timers.set_people(G, {10: {2}}, T + 1600)
    timers.tick(T + CYCLE)
    timers.set_people(G, {10: {1, 2}}, T + CYCLE + 100)
    assert timers.present(10, 1)
    assert store.misses(10) == {}


def test_a_limit_of_zero_never_marks_anyone(store, timers):
    room(store, limit=0)
    breaks = play(timers, 5)
    assert all(not b.warned and not b.removed for b in breaks)
    assert store.misses(10) == {}


def test_a_limit_of_two(store, timers):
    room(store, limit=2)
    first, second = play(timers, 2)
    assert (first.warned, first.removed) == ({1}, set())
    assert (second.warned, second.removed) == (set(), {1})


def test_a_round_with_a_disconnect_marks_nobody(store, timers):
    play(timers, 1)
    timers.tick(T + CYCLE)
    timers.pause(T + CYCLE + 100)
    timers.start_over({G: {10: {1}}}, T + CYCLE + 110)
    timers.tick(T + CYCLE + 1500)
    assert store.misses(10) == {1: 1}
    timers.tick(T + 2 * CYCLE)  # the round after it counts again
    assert timers.tick(T + 2 * CYCLE + 1500)[0].warned == {1}


def test_misses_survive_a_restart(store, timers):
    play(timers, 2)
    again = Asking(store)
    again.start_over({G: {10: {1}}}, T + CYCLE + 1550)
    again.tick(T + 2 * CYCLE)
    assert again.tick(T + 2 * CYCLE + 1500)[0].removed == {1}


def test_a_round_noticed_late_marks_nobody(store, timers):
    timers.set_people(G, {10: {1}}, T)
    timers.tick(T + CYCLE + 6)  # the first round and the break passed unseen
    assert store.misses(10) == {1: 1}
    timers.tick(T + CYCLE + 1500)
    assert store.misses(10) == {1: 1}


def test_the_timer_stopping_clears_misses(store, timers):
    play(timers, 1)
    timers.set_people(G, {}, T + 1550)
    timers.tick(T + 1610)
    assert store.misses(10) == {}


def test_lowering_the_limit_removes_only_people_who_just_missed_a_round(store, timers):
    store.set_misses(10, 2, 4)  # not in the room now
    room(store, limit=2)
    first, second = play(timers, 2)
    assert (first.removed, second.removed) == (set(), {1})


def test_a_round_without_a_button_marks_nobody(store):
    room(store)
    timers = FocusTimers(store)
    timers.start_over({}, T)
    [event] = timers.set_people(G, {10: {1}}, T)
    timers.tick(T + 1500)
    assert store.misses(10) == {}
    timers.asked(10, event.end)  # an answer that arrives after the round is over
    [event] = timers.tick(T + CYCLE)
    timers.tick(T + CYCLE + 1500)
    assert store.misses(10) == {}

