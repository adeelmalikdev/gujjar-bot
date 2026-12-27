import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import discord
import pytest

from fakes import G, FakeChannel, broken
from gujjarbot import bot as bot_module
from gujjarbot.bot import GujjarBot
from gujjarbot.focus import PhaseStarted, TimerStopped
from gujjarbot.focus_discord import PresentView, round_text
from gujjarbot.store import FocusRoom

T = 1_000_000


@pytest.fixture
def clock(monkeypatch):
    clock = NS(now=T)
    monkeypatch.setattr(bot_module, "unix_now", lambda: clock.now)
    return clock


@pytest.fixture
def channel():
    return FakeChannel()


@pytest.fixture
def bot(store, clock, channel, monkeypatch):
    bot = GujjarBot(store)
    monkeypatch.setattr(bot, "get_channel", {10: channel}.get)
    store.set_focus_room(FocusRoom(G, 10, 25, 5))
    bot.timers.start_over({}, T)
    return bot


def voice(channel_id=10):
    return NS(channel=NS(id=channel_id) if channel_id else None, self_video=False, self_stream=False)


def member(channel, user_id=1):
    return NS(id=user_id, display_name=f"user{user_id}", bot=False, guild=channel.guild)


async def join(bot, channel, user_id=1):
    await bot.on_voice_state_update(member(channel, user_id), voice(None), voice())
    await bot.rooms.settle()


async def leave(bot, channel, user_id=1):
    await bot.on_voice_state_update(member(channel, user_id), voice(), voice(None))
    await bot.rooms.settle()


async def tick(bot, clock, now):
    clock.now = now
    await bot.tick_timers.coro(bot)
    await bot.rooms.settle()


def focus(end=T + 1500, people=(1, 2), warned=()):
    return PhaseStarted(G, 10, True, end, frozenset(people), frozenset(warned))


def pause(end=T + 1800, people=(1, 2), warned=(), removed=()):
    return PhaseStarted(G, 10, False, end, frozenset(people), frozenset(warned), frozenset(removed))


ROOM = FocusRoom(G, 10, 25, 5)


# What the messages say


def test_focus_message():
    assert round_text(focus(warned=[1]), ROOM, penalised=True, can_remove=True) == (
        "**Focus** until <t:1001500:t> (<t:1001500:R>). <@1> <@2>\n"
        "No texting: each message costs 0.1 points after one warning.\n"
        "Press **Present** once before the round ends.\n"
        "<@1>, you've missed 2 rounds in a row. Miss this one and you'll be removed from the channel."
    )


def test_break_message():
    assert round_text(pause(people=(1, 2, 3), warned=[1], removed=[3]), ROOM, True, True) == (
        "**Break** until <t:1001800:t> (<t:1001800:R>). <@1> <@2>\n"
        "<@1>, you didn't press Present. Miss the next focus round too and you'll be removed from the channel.\n"
        "<@3> was removed for missing 3 rounds in a row. You can rejoin any time."
    )


def test_a_limit_of_two_reads_naturally():
    text = round_text(focus(warned=[1]), FocusRoom(G, 10, 25, 5, presence_limit=2), True, True)
    assert "you've missed 1 round. Miss this one" in text


def test_without_move_members_nobody_is_said_to_be_removed():
    text = round_text(pause(removed=[3], warned=[1]), ROOM, True, can_remove=False)
    assert "<@3> missed 3 rounds in a row." in text
    assert "removed" not in text
    assert "removed" not in round_text(focus(warned=[1]), ROOM, True, can_remove=False)


def test_lines_for_switched_off_rules_are_left_out():
    plain = FocusRoom(G, 10, 25, 5, penalty_seconds=360, presence_limit=0)
    assert round_text(focus(), plain, penalised=False, can_remove=True).count("\n") == 0


def test_a_full_room_still_fits_in_a_message():
    people = range(10**19, 10**19 + 99)
    event = pause(people=people, warned=list(people)[:49], removed=list(people)[49:])
    text = round_text(event, ROOM, True, True)
    assert len(text) <= 2000
    assert "and 19 more" in text
    assert len(round_text(focus(people=people, warned=people), ROOM, True, True)) <= 2000


# Running a room


def test_joining_announces_focus_and_the_break_replaces_it(bot, clock, channel):
    async def session():
        await join(bot, channel)
        await tick(bot, clock, T + 1500)

    asyncio.run(session())
    first, second = channel.sent
    assert first.content.startswith("**Focus** until <t:1001500:t>") and "<@1>" in first.content
    mentions = first.allowed_mentions
    assert mentions.users is True and not mentions.everyone and not mentions.roles
    assert isinstance(first.view, PresentView)
    assert second.content.startswith("**Break**") and second.view is None
    assert channel.deleted == [10001]


def test_no_button_when_the_presence_check_is_off(bot, store, clock, channel):
    store.set_focus_room(FocusRoom(G, 10, 25, 5, presence_limit=0))
    asyncio.run(join(bot, channel))
    assert channel.sent[0].view is None


def test_an_empty_room_loses_its_message(bot, clock, channel, store):
    async def session():
        await join(bot, channel)
        await leave(bot, channel)
        await tick(bot, clock, T + 60)

    asyncio.run(session())
    assert len(channel.sent) == 1 and channel.deleted == [10001]
    assert store.round_message(10) is None


def removal(bot, channel):
    async def session():
        await bot.rooms.handle([pause(removed=[3])])

    asyncio.run(session())


def test_someone_who_missed_too_many_rounds_is_removed(bot, channel):
    person = channel.add_member(3)
    removal(bot, channel)
    person.move_to.assert_awaited_once()
    assert person.move_to.call_args.args == (None,)


def test_someone_who_moved_on_is_left_alone(bot, channel):
    person = channel.add_member(3, in_channel=11)
    removal(bot, channel)
    person.move_to.assert_not_awaited()


def test_nobody_is_moved_without_permission(bot, channel):
    channel.permissions.update(move_members=False)
    person = channel.add_member(3)
    removal(bot, channel)
    person.move_to.assert_not_awaited()
    assert "<@3> missed 3 rounds in a row." in channel.sent[0].content


def test_failures_are_logged_and_the_next_phase_still_goes_out(bot, clock, channel, caplog):
    stuck, other = channel.add_member(3), channel.add_member(4)
    stuck.move_to.side_effect = broken()
    channel.fail_sends = 1

    async def session():
        await bot.rooms.handle([focus()])
        await bot.rooms.handle([pause(removed=[3, 4])])

    asyncio.run(session())
    assert len(channel.sent) == 1
    other.move_to.assert_awaited_once()
    assert "Could not post" in caplog.text and "Could not remove member 3" in caplog.text


def test_a_deleted_round_message_does_not_matter(bot, store, channel):
    store.set_round_message(10, 77)
    gone = NS(delete=AsyncMock(side_effect=discord.NotFound(NS(status=404, reason="gone"), "gone")))
    channel.get_partial_message = lambda message_id: gone if message_id == 77 else NS(id=message_id)
    asyncio.run(bot.rooms.handle([focus()]))
    assert len(channel.sent) == 1


def test_deleting_the_channel_stops_the_timer(bot, store, clock, channel):
    async def session():
        await join(bot, channel)
        await bot.on_guild_channel_delete(channel)
        await tick(bot, clock, T + 1500)

    asyncio.run(session())
    assert store.focus_rooms() == [] and store.timers() == []
    assert len(channel.sent) == 1


def test_reconnecting_carries_on(bot, store, clock, channel):
    async def session():
        await join(bot, channel)
        clock.now += 100
        await bot.on_disconnect()
        clock.now += 30
        await bot.on_resumed()
        await tick(bot, clock, T + 1500)

    asyncio.run(session())
    assert [m.content.split()[0] for m in channel.sent] == ["**Focus**", "**Break**"]


def test_a_failing_timer_does_not_stop_the_loop(bot, monkeypatch, caplog):
    monkeypatch.setattr(bot.timers, "tick", lambda now: 1 / 0)
    asyncio.run(bot.tick_timers.coro(bot))
    assert "Could not run the timers" in caplog.text


# The Present button


def press(bot, user_id=1):
    ask = NS(
        client=bot, user=NS(id=user_id), guild_id=G, channel_id=10, response=NS(send_message=AsyncMock())
    )

    async def session():
        view = PresentView()
        await view.children[0].callback(ask)

    return ask, session


def test_present_button(bot, store, clock, channel):
    answers = []

    async def answer(user_id=1):
        ask, session = press(bot, user_id)
        await session()
        call = ask.response.send_message.call_args
        assert call.kwargs == {"ephemeral": True}
        answers.append(call.args[0])

    async def session():
        await join(bot, channel)
        await answer()
        await answer(user_id=2)
        await tick(bot, clock, T + 1500)
        await answer()
        await bot.rooms.handle(bot.timers.remove_room(10, T + 1600))
        await answer()

    asyncio.run(session())
    nothing = "There's no focus round to mark right now."
    assert answers == ["You're marked present.", "Join the voice channel first.", nothing, nothing]


def test_the_button_keeps_working_after_a_restart():
    async def session():
        view = PresentView()
        assert view.is_persistent()
        assert view.children[0].custom_id == "focus-present"

    asyncio.run(session())


def test_stopping_sends_nothing(bot, channel):
    asyncio.run(bot.rooms.handle([TimerStopped(G, 10)]))
    assert channel.sent == []


# Only rounds with a button count


def play(bot, clock, channel, rounds):
    async def session():
        await join(bot, channel)
        for number in range(rounds):
            await tick(bot, clock, T + 1800 * number + 1500)
            await tick(bot, clock, T + 1800 * (number + 1))

    asyncio.run(session())


def test_ignoring_the_button_three_times_gets_you_removed(bot, clock, channel):
    person = channel.add_member(1)
    play(bot, clock, channel, 3)
    person.move_to.assert_awaited_once()


def test_nobody_is_removed_if_the_button_could_not_be_posted(bot, clock, channel, store):
    person = channel.add_member(1)
    channel.fail_sends = 99
    play(bot, clock, channel, 4)
    person.move_to.assert_not_awaited()
    assert store.misses(10) == {}


def test_turning_the_check_on_mid_round_does_not_count_that_round(bot, clock, channel, store):
    store.set_focus_room(FocusRoom(G, 10, 25, 5, presence_limit=0))

    async def session():
        await join(bot, channel)
        store.set_focus_room(FocusRoom(G, 10, 25, 5, presence_limit=2))
        await tick(bot, clock, T + 1500)

    asyncio.run(session())
    assert store.misses(10) == {}
    assert "Present" not in channel.sent[-1].content


# Starting up, in the order discord.py reports it


def restart(store, clock, channel, monkeypatch, away):
    """Stop the bot 10 minutes into a round, and start it again."""
    store.set_focus_room(FocusRoom(G, 10, 25, 5))
    voices = {1: voice()}
    guild = channel.guild
    guild.voice_channels, guild.stage_channels = [NS(id=10, voice_states=voices)], []
    guild.get_member = lambda user_id: member(channel, user_id)
    monkeypatch.setattr(GujjarBot, "guilds", property(lambda self: [guild]))

    async def start():
        bot = GujjarBot(store)
        monkeypatch.setattr(bot, "get_channel", {10: channel}.get)
        await bot.tick_timers.coro(bot)  # the loop starts before the connection
        await bot.on_connect()
        await bot.on_guild_available(guild)
        await bot.on_voice_state_update(member(channel), voice(), voice())
        await bot.on_ready()
        await bot.rooms.settle()
        return bot

    async def session():
        bot = await start()
        for _ in range(10):
            await tick(bot, clock, clock.now + 60)
        await bot.close()
        clock.now += away
        return await start()

    return asyncio.run(session())


def test_a_quick_restart_keeps_the_round(store, clock, channel, monkeypatch):
    bot = restart(store, clock, channel, monkeypatch, away=20)
    assert len(channel.sent) == 1
    [timer] = store.timers()
    assert timer.end == T + 1500
    asyncio.run(tick(bot, clock, T + 1500))
    assert channel.sent[-1].content.startswith("**Break**")
    bot.tracker.save(clock.now)
    [total] = store.focus_totals(G, 0, 10**10)
    assert total.seconds == 1480


def test_a_long_stop_starts_a_new_round_and_forgets_misses(store, clock, channel, monkeypatch):
    store.set_misses(10, 1, 2)
    bot = restart(store, clock, channel, monkeypatch, away=3 * 3600)
    [timer] = store.timers()
    assert (timer.start, timer.focus) == (clock.now, True)
    assert store.misses(10) == {}
    assert len(channel.sent) == 2
    clock.now += 1500
    bot.tracker.save(clock.now)
    [total] = store.focus_totals(G, 0, 10**10)
    assert total.seconds == 600 + 1500
