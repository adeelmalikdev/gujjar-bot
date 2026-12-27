from gujjarbot.store import Store, VoiceState
from helpers import at

H = 3600
GUILD = 1
END = at("2030-01-01 00:00")


def add(store, start, end, camera=False, screen=False, user=1, channel=10, guild=GUILD, name=None):
    state = VoiceState(guild, user, name or f"user{user}", channel, camera, screen)
    row = store.add_stretch(state, start)
    store.set_end([row], end)
    return row


def totals_for(store, since=0, until=END, guild=GUILD):
    return {t.user_id: t for t in store.totals(guild, since, until)}


def test_both_on_counts_once(store):
    add(store, 0, H, camera=True, screen=True)
    t = totals_for(store)[1]
    assert (t.seconds, t.camera_seconds, t.screen_seconds) == (H, H, H)


def test_camera_then_screen_counts_two_hours(store):
    add(store, 0, H, camera=True)
    add(store, H, 2 * H, screen=True)
    t = totals_for(store)[1]
    assert (t.seconds, t.camera_seconds, t.screen_seconds) == (2 * H, H, H)


def test_voice_only_earns_nothing(store):
    add(store, 0, H)
    assert totals_for(store) == {}


def test_session_across_midnight_is_split(store):
    midnight = at("2026-12-28 00:00")
    add(store, at("2026-12-27 23:00"), at("2026-12-28 01:00"), camera=True)
    assert totals_for(store, at("2026-12-27 00:00"), midnight)[1].seconds == H
    assert totals_for(store, midnight, at("2026-12-29 00:00"))[1].seconds == H


def test_excluding_a_channel_applies_to_past_hours_and_can_be_undone(store):
    add(store, 0, H, screen=True, channel=99)
    store.exclude(GUILD, 99)
    store.exclude(GUILD, 99)  # twice is harmless
    assert store.excluded(GUILD) == {99}
    assert totals_for(store) == {}
    store.include(GUILD, 99)
    assert store.excluded(GUILD) == set()
    assert totals_for(store)[1].seconds == H


def test_excluding_in_one_server_leaves_others_alone(store):
    add(store, 0, H, camera=True, channel=10, guild=2)
    store.exclude(GUILD, 10)
    assert store.excluded(2) == set()
    assert totals_for(store, guild=2)[1].seconds == H


def test_servers_are_kept_apart(store):
    add(store, 0, H, camera=True, guild=1, name="One")
    add(store, 0, 2 * H, camera=True, guild=2, name="Two")
    assert [(t.name, t.seconds) for t in store.totals(1, 0, END)] == [("One", H)]
    assert [(t.name, t.seconds) for t in store.totals(2, 0, END)] == [("Two", 2 * H)]


def test_ranked_by_exact_seconds(store):
    add(store, 0, 3600, camera=True, user=1, name="Aaa")
    add(store, 0, 3601, camera=True, user=2, name="Zzz")
    assert [t.user_id for t in store.totals(GUILD, 0, END)] == [2, 1]


def test_ties_are_ordered_by_name(store):
    add(store, 0, H, camera=True, user=1, name="bilal")
    add(store, 0, H, camera=True, user=2, name="Ayesha")
    assert [t.name for t in store.totals(GUILD, 0, END)] == ["Ayesha", "bilal"]


def test_latest_name_is_used(store):
    add(store, 0, H, camera=True, name="Old")
    add(store, H, 2 * H, name="New")
    assert totals_for(store)[1].name == "New"


def test_end_never_moves_backwards(store):
    row = add(store, 0, H, camera=True)
    store.set_end([row], 10)
    assert totals_for(store)[1].seconds == H


def test_data_survives_reopening(tmp_path):
    path = str(tmp_path / "keep.db")
    first = Store(path)
    add(first, 0, H, camera=True)
    before = first.totals(GUILD, 0, END)
    first.close()
    second = Store(path)
    assert before and second.totals(GUILD, 0, END) == before
    second.close()
