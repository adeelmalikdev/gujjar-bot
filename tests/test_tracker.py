from dataclasses import replace

import pytest

from gujjarbot.store import VoiceState
from gujjarbot.tracker import Tracker

G = 1
END = 10**10
cam = VoiceState(G, 1, "Ayesha", 10, True, False)


@pytest.fixture
def tracker(store):
    return Tracker(store)


def seconds(store, guild=G):
    return next((t.seconds for t in store.totals(guild, 0, END) if t.user_id == 1), 0)


def test_toggling_and_switching_channels_keeps_earned_time(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.update(G, 1, replace(cam, channel_id=11), 600)
    tracker.update(G, 1, replace(cam, channel_id=11, camera=False), 1200)
    tracker.update(G, 1, None, 5000)
    assert seconds(store) == 1200


def test_time_in_progress_counts_after_save(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.save(1800)
    assert seconds(store) == 1800


def test_unchanged_update_keeps_the_same_stretch(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.update(G, 1, cam, 50)  # such as muting
    tracker.save(100)
    assert seconds(store) == 100
    assert store._db.execute("SELECT COUNT(*) FROM stretches").fetchone() == (1,)


def test_crash_keeps_time_up_to_last_save(store):
    first = Tracker(store)
    first.update(G, 1, cam, 0)
    first.save(3600)
    second = Tracker(store)  # new process, back 1000 s later
    second.start_over([cam], 4600)
    second.save(4700)
    assert seconds(store) == 3700


def test_long_dropout_is_not_counted(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.pause(100)
    tracker.save(500)
    tracker.resume(1100)
    tracker.save(1200)
    assert seconds(store) == 200


def test_short_dropout_is_counted(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.pause(100)
    tracker.resume(130)
    tracker.save(200)
    assert seconds(store) == 200


def test_sixty_seconds_is_still_a_short_dropout(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.pause(100)
    tracker.resume(160)
    tracker.save(200)
    assert seconds(store) == 200


def test_second_pause_keeps_the_first_time(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.pause(100)
    tracker.pause(500)
    tracker.resume(520)
    tracker.save(600)
    assert seconds(store) == 100 + 80


def test_leaving_during_a_dropout_ends_at_the_pause(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.pause(100)
    tracker.update(G, 1, None, 900)
    tracker.resume(900)
    tracker.save(1000)
    assert seconds(store) == 100


def test_change_during_a_dropout_starts_when_seen(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.pause(100)
    tracker.update(G, 1, replace(cam, screen=True), 900)
    tracker.resume(900)
    tracker.save(1000)
    assert seconds(store) == 200


def test_reconnecting_without_resume_does_not_fill_the_gap(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.pause(100)
    tracker.start_guild(G, [cam], 900)
    tracker.start_over([cam], 900)
    tracker.save(1000)
    assert seconds(store) == 200


def test_starting_over_while_disconnected_waits_for_the_connection(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.pause(100)
    tracker.start_over([cam], 101, connected=False)
    tracker.save(5000)
    tracker.resume(9000)
    tracker.save(9010)
    assert seconds(store) == 110


def test_failed_save_at_a_dropout_still_pauses(store, tracker, monkeypatch):
    tracker.update(G, 1, cam, 0)
    tracker.save(60)
    with monkeypatch.context() as patch:
        patch.setattr(store, "set_end", lambda *args: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            tracker.pause(100)
    tracker.save(5000)
    assert seconds(store) == 60


def test_already_on_camera_at_startup(store, tracker):
    tracker.start_over([cam], 50)
    tracker.save(150)
    assert seconds(store) == 100


def test_leaving_when_not_tracked_is_harmless(store, tracker):
    tracker.update(G, 1, None, 100)
    tracker.save(200)
    assert seconds(store) == 0


def test_start_guild_replaces_what_it_was_tracking(store, tracker):
    tracker.start_guild(G, [cam], 0)
    tracker.start_guild(G, [cam], 100)
    tracker.save(200)
    assert seconds(store) == 200


def test_stop_guild_only_stops_that_guild(store, tracker):
    tracker.update(1, 1, cam, 0)
    tracker.update(2, 1, replace(cam, guild_id=2), 0)
    tracker.stop_guild(1, 100)
    tracker.save(300)
    assert (seconds(store, 1), seconds(store, 2)) == (100, 300)


def test_people_lists_who_is_in_each_channel(store, tracker):
    tracker.update(G, 1, cam, 0)
    tracker.update(G, 2, replace(cam, user_id=2, camera=False), 0)
    tracker.update(G, 3, replace(cam, user_id=3, channel_id=11), 0)
    tracker.update(G, 4, replace(cam, user_id=4), 0)
    tracker.update(G, 4, None, 5)
    tracker.update(2, 5, replace(cam, guild_id=2, user_id=5, channel_id=20), 0)
    assert tracker.people(G) == {10: {1, 2}, 11: {3}}
