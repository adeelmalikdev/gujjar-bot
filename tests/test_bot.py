import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, PropertyMock

import aiohttp
import discord
import pytest

from gujjarbot import __main__ as main_module
from gujjarbot import bot as bot_module
from gujjarbot.bot import GujjarBot, LeaderboardView, make_embed, to_state
from gujjarbot.periods import Period
from gujjarbot.store import VoiceState

G, H = 1, 3600
END = 10**10


@pytest.fixture
def clock(monkeypatch):
    clock = NS(now=1_000_000)
    monkeypatch.setattr(bot_module, "unix_now", lambda: clock.now)
    return clock


@pytest.fixture
def bot(store, clock):
    return GujjarBot(store)


def voice(channel_id=10, video=False, stream=False):
    channel = NS(id=channel_id) if channel_id else None
    return NS(channel=channel, self_video=video, self_stream=stream)


def person(user_id=1, name="Ayesha", is_bot=False, guild=None):
    return NS(id=user_id, display_name=name, bot=is_bot, guild=guild)


def server(voices, members=(), afk=None, fetch_member=None):
    """A guild with one voice channel. `voices` maps member id to voice state."""
    cached = {m.id: m for m in members}
    return NS(
        id=G,
        afk_channel=NS(id=afk) if afk else None,
        voice_channels=[NS(id=10, voice_states=voices)],
        stage_channels=[],
        get_member=cached.get,
        fetch_member=fetch_member or AsyncMock(side_effect=AssertionError("should not fetch")),
    )


def interaction(user_id=1, name="Ayesha", guild_id=G):
    return NS(
        user=person(user_id, name),
        guild_id=guild_id,
        response=NS(send_message=AsyncMock(), edit_message=AsyncMock(), is_done=lambda: False),
        followup=NS(send=AsyncMock()),
        edit_original_response=AsyncMock(),
        command=None,
    )


def seconds(store, user=1):
    return next((t.seconds for t in store.totals(G, 0, END) if t.user_id == user), 0)


def earn(store, user, name, start, length):
    row = store.add_stretch(VoiceState(G, user, name, 10, True, False), start)
    store.set_end([row], start + length)


# Reading Discord's voice state


def test_camera_and_stream_are_read():
    state = to_state(G, 1, "Ayesha", False, voice(video=True, stream=True), None)
    assert state == VoiceState(G, 1, "Ayesha", 10, camera=True, screen=True)


def test_camera_and_stream_are_not_mixed_up():
    state = to_state(G, 1, "Ayesha", False, voice(video=True), 77)
    assert (state.camera, state.screen) == (True, False)


def test_bots_are_ignored():
    assert to_state(G, 1, "LionBot", True, voice(video=True), None) is None


def test_afk_channel_is_ignored():
    assert to_state(G, 1, "Ayesha", False, voice(channel_id=77, video=True), 77) is None


def test_not_in_a_channel():
    assert to_state(G, 1, "Ayesha", False, voice(channel_id=None), None) is None


# Events


def test_already_on_camera_at_startup_earns_from_then(bot, store, clock, monkeypatch):
    guild = server({1: voice(video=True)}, [person()])
    monkeypatch.setattr(GujjarBot, "guilds", PropertyMock(return_value=[guild]))

    async def session():
        await bot.on_connect()
        await bot.on_ready()

    asyncio.run(session())
    clock.now += 100
    bot.tracker.save(clock.now)
    assert seconds(store) == 100


def test_ready_arriving_after_another_drop_does_not_count_offline_time(bot, store, clock, monkeypatch):
    guild = server({1: voice(video=True)}, [person()])
    monkeypatch.setattr(GujjarBot, "guilds", PropertyMock(return_value=[guild]))

    async def session():
        await bot.on_connect()
        await bot.on_disconnect()
        await bot.on_ready()  # discord.py sends this late, from a timer
        clock.now += 2 * H
        bot.tracker.save(clock.now)
        await bot.on_resumed()
        clock.now += 100
        bot.tracker.save(clock.now)

    asyncio.run(session())
    assert seconds(store) == 100


def test_member_missing_from_the_cache_is_fetched(bot, store, clock):
    guild = server({1: voice(video=True)}, fetch_member=AsyncMock(return_value=person(name="Fetched")))
    asyncio.run(bot.on_guild_available(guild))
    clock.now += 100
    bot.tracker.save(clock.now)
    assert store.totals(G, 0, END)[0].name == "Fetched"


@pytest.mark.parametrize(
    "error",
    [
        discord.HTTPException(NS(status=500, reason="broken"), "broken"),
        aiohttp.ClientError("no route"),
        OSError("reset"),
        asyncio.TimeoutError(),
    ],
)
def test_one_failed_fetch_does_not_stop_the_others(bot, store, clock, error):
    guild = server({1: voice(video=True), 2: voice(video=True)}, [person()], fetch_member=AsyncMock(side_effect=error))
    asyncio.run(bot.on_guild_available(guild))
    clock.now += 100
    bot.tracker.save(clock.now)
    assert (seconds(store, 1), seconds(store, 2)) == (100, 0)


def test_leaving_while_a_name_is_fetched_is_noticed(bot, store, clock):
    voices = {1: voice(video=True), 2: voice(video=True)}

    async def fetch_member(user_id):
        del voices[1]  # member 1 leaves in the meantime
        return person(user_id)

    asyncio.run(bot.on_guild_available(server(voices, [person()], fetch_member=fetch_member)))
    clock.now += 100
    bot.tracker.save(clock.now)
    assert (seconds(store, 1), seconds(store, 2)) == (0, 100)


def test_voice_updates_and_dropouts_reach_the_tracker(bot, store, clock):
    member = person(guild=server({}))

    async def session():
        await bot.on_voice_state_update(member, voice(None), voice(video=True))
        clock.now += 100
        await bot.on_disconnect()
        clock.now += 1000
        await bot.on_resumed()
        clock.now += 10
        await bot.on_voice_state_update(member, voice(video=True), voice(None))

    asyncio.run(session())
    assert seconds(store) == 110


def test_leaving_a_server_stops_its_time(bot, store, clock):
    member = person(guild=server({}))

    async def session():
        await bot.on_voice_state_update(member, voice(None), voice(video=True))
        clock.now += 100
        await bot.on_guild_unavailable(NS(id=G))
        clock.now += 100

    asyncio.run(session())
    bot.tracker.save(clock.now)
    assert seconds(store) == 100


def test_closing_saves_the_last_seconds(bot, store, clock):
    async def session():
        await bot.on_voice_state_update(person(guild=server({})), voice(None), voice(video=True))
        clock.now += 42
        await bot.close()

    asyncio.run(session())
    assert seconds(store) == 42


def test_a_failed_last_save_still_disconnects(bot, monkeypatch, caplog):
    monkeypatch.setattr(bot.tracker, "save", lambda now: 1 / 0)
    asyncio.run(bot.close())
    assert bot.is_closed()
    assert "Could not save" in caplog.text


def test_making_a_busy_channel_the_afk_channel_stops_its_points(bot, store, clock):
    voices = {1: voice(video=True)}
    before, after = server(voices, [person()]), server(voices, [person()], afk=10)

    async def session():
        await bot.on_guild_available(before)
        clock.now += 100
        await bot.on_guild_update(before, after)
        clock.now += 100

    asyncio.run(session())
    bot.tracker.save(clock.now)
    assert seconds(store) == 100


def test_saving_carries_on_after_an_error(bot, monkeypatch, caplog):
    def broken(now):
        raise OSError("disk full")

    monkeypatch.setattr(bot.tracker, "save", broken)
    asyncio.run(bot.save_every_minute.coro(bot))
    assert "Could not save" in caplog.text


# Setup


def test_only_needed_intents(bot):
    assert {name for name, on in bot.intents if on} == {"guilds", "voice_states", "guild_messages"}


def test_commands_are_registered(bot):
    commands = {c.name: c for c in bot.tree.get_commands()}
    assert set(commands) == {"credibility-points", "credibility-channels", "focus-room"}
    assert all(c.guild_only for c in commands.values())
    assert commands["credibility-channels"].default_permissions == discord.Permissions(manage_guild=True)
    for command in commands.values():
        command.to_dict(bot.tree)  # what Discord is sent


def test_points_can_be_looked_up_for_people_who_left(bot):
    # A Member option fails for them. A User option still gives members in the server.
    option = bot.tree.get_command("credibility-points")._params["member"]
    assert option._annotation.__class__.__name__ != "MemberTransformer"


def test_embed_uses_brand_colour_and_footer():
    embed = make_embed("This week", "text")
    assert embed.title == "Credibility Points: This week"
    assert embed.colour.value == 0xC00D52
    assert embed.footer.text == "Cam on, parhai on."


def test_missing_token_gives_a_clear_error(monkeypatch, tmp_path):
    monkeypatch.setattr(main_module, "ENV_FILE", tmp_path / ".env")
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    with pytest.raises(SystemExit) as error:
        main_module.main()
    assert str(error.value) == "DISCORD_TOKEN is missing from .env"


# Commands


def run_command(bot, name, *args):
    return bot.tree.get_command(name).callback(*args)


def test_leaderboard_opens_on_this_week_with_time_in_progress(bot, clock):
    async def session():
        await bot.on_voice_state_update(person(guild=server({})), voice(None), voice(video=True))
        clock.now += 2 * H
        ask = interaction()
        await run_command(bot, "credibility-points", ask, None)
        return ask.response.send_message.call_args.kwargs

    sent = asyncio.run(session())
    assert sent["embed"].title == "Credibility Points: This week"
    assert "Ayesha: #1, 2.0 pts" in sent["embed"].description
    assert [(b.label, b.disabled) for b in sent["view"].children] == [
        ("Today", False),
        ("This week", True),
        ("This month", False),
        ("All time", False),
    ]


def test_one_members_points_have_no_buttons(bot, store, clock):
    earn(store, 2, "Bi*lal*", clock.now - H, H)
    ask = interaction()
    asyncio.run(run_command(bot, "credibility-points", ask, person(2, "Bi*lal*")))
    sent = ask.response.send_message.call_args.kwargs
    assert "view" not in sent
    assert sent["embed"].title == r"Credibility Points: Bi\*lal\*"
    assert all(period.value in sent["embed"].description for period in Period)


def test_button_switches_the_period(bot, store, clock):
    earn(store, 1, "Ayesha", 0, H)  # long before this week

    async def session():
        view = LeaderboardView(bot, interaction())
        click = interaction()
        await view.children[3].callback(click)
        return click.response.edit_message.call_args.kwargs

    edited = asyncio.run(session())
    assert edited["embed"].title == "Credibility Points: All time"
    assert "Ayesha: #1, 1.0 pts" in edited["embed"].description
    assert [b.disabled for b in edited["view"].children] == [False, False, False, True]


def test_other_people_cannot_use_the_buttons(bot):
    async def session():
        view = LeaderboardView(bot, interaction(user_id=1))
        assert await view.interaction_check(interaction(user_id=1))
        other = interaction(user_id=2)
        assert not await view.interaction_check(other)
        return other.response.send_message.call_args

    call = asyncio.run(session())
    assert call.args == ("Run /credibility-points to see your own.",)
    assert call.kwargs == {"ephemeral": True}


def test_buttons_go_away_using_the_latest_click(bot):
    # Discord stops accepting edits through an interaction after 15 minutes,
    # so the first one may be too old by the time the buttons expire.
    async def session():
        first, click = interaction(), interaction()
        view = LeaderboardView(bot, first)
        assert view.timeout == 600
        await view.children[0].callback(click)
        await view.on_timeout()
        first.edit_original_response.assert_not_called()
        click.edit_original_response.assert_awaited_once_with(view=None)

    asyncio.run(session())


def channels(bot, action, channel=None):
    ask = interaction()
    asyncio.run(run_command(bot, "credibility-channels", ask, action, channel))
    call = ask.response.send_message.call_args
    assert call.kwargs["ephemeral"] is True
    return call.args[0]


def test_channels_can_be_excluded_listed_and_counted_again(bot, store):
    channel = NS(id=99, mention="<#99>")
    assert "<#99>" in channels(bot, "Exclude", channel)
    assert store.excluded(G) == {99}
    assert "<#99>" in channels(bot, "Show list")
    channels(bot, "Count again", channel)
    assert store.excluded(G) == set()
    assert "<#" not in channels(bot, "Show list")


@pytest.mark.parametrize("action", ["Exclude", "Count again"])
def test_missing_channel_is_asked_for(bot, action):
    assert channels(bot, action) == "Choose a voice channel too."


def test_a_long_channel_list_still_fits_in_a_message(bot, store):
    for i in range(300):
        store.exclude(G, 10**18 + i)
    text = channels(bot, "Show list")
    assert len(text) <= 2000
    assert "more" in text


def test_command_errors_are_logged_and_answered(bot, caplog):
    ask = interaction()
    asyncio.run(bot.tree.on_error(ask, discord.app_commands.AppCommandError("secret detail")))
    ask.response.send_message.assert_awaited_once_with("Something went wrong. Please try again.", ephemeral=True)
    assert "secret detail" in caplog.text


def test_button_errors_are_answered_even_after_a_reply(bot):
    ask = interaction()
    ask.response.is_done = lambda: True

    async def session():
        view = LeaderboardView(bot, interaction())
        await view.on_error(ask, RuntimeError("boom"), view.children[0])

    asyncio.run(session())
    ask.followup.send.assert_awaited_once_with("Something went wrong. Please try again.", ephemeral=True)
