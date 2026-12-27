from gujjarbot.store import Store
from helpers import END, GUILD, H, add, at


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


# Penalties


def fine(store, seconds, at=H, user=1, channel=10, message=1, warning=False):
    return store.add_texting(message, GUILD, channel, user, at, warning, seconds)


def test_penalty_comes_off_the_points(store):
    add(store, 0, 2 * H, camera=True)
    assert fine(store, 360)
    t = totals_for(store)[1]
    assert (t.seconds, t.penalty_seconds, t.camera_seconds) == (2 * H - 360, 360, 2 * H)


def test_several_penalties_do_not_multiply_the_hours(store):
    add(store, 0, H, camera=True)
    add(store, H, 2 * H, screen=True)
    for message in range(3):
        fine(store, 360, message=message)
    t = totals_for(store)[1]
    assert (t.seconds, t.penalty_seconds) == (2 * H - 1080, 1080)


def test_points_never_go_below_zero(store):
    add(store, 0, 100, camera=True)
    fine(store, 360)
    assert totals_for(store)[1].seconds == 0
    assert store.balance(GUILD, 1, END) == 0


def test_balance_is_one_persons_all_time_points(store):
    add(store, 0, H, camera=True, user=1)
    add(store, 0, 2 * H, camera=True, user=2)
    fine(store, 360, user=1)
    assert [store.balance(GUILD, user, END) for user in (1, 2, 3)] == [H - 360, 2 * H, 0]


def test_penalty_counts_only_in_its_period(store):
    add(store, 0, H, camera=True)
    fine(store, 360, at=5 * H)
    assert totals_for(store, 0, 2 * H)[1].seconds == H
    assert totals_for(store)[1].seconds == H - 360


def test_someone_penalised_without_earning_in_the_period_is_listed_at_zero(store):
    add(store, 0, H, camera=True)
    fine(store, 360, at=5 * H)
    t = totals_for(store, 4 * H, END)[1]
    assert (t.name, t.seconds, t.penalty_seconds) == ("user1", 0, 360)


def test_a_warning_alone_does_not_list_anyone(store):
    fine(store, 0, warning=True)
    assert totals_for(store) == {}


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
    assert not store.warned(10, 2, 0, 200)


def test_a_penalty_is_not_a_warning(store):
    fine(store, 360, at=100)
    assert not store.warned(10, 1, 0, 200)
