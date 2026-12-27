import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import discord
import pytest

from fakes import G, FakeChannel
from gujjarbot import bot as bot_module
from gujjarbot.bot import GujjarBot
from gujjarbot.store import FocusRoom, VoiceState

T = 1_000_000


@pytest.fixture
def channel():
    return FakeChannel()


@pytest.fixture
def bot(store, channel, monkeypatch):
    monkeypatch.setattr(bot_module, "unix_now", lambda: T)
    bot = GujjarBot(store)
    monkeypatch.setattr(bot, "get_channel", {10: channel}.get)
    bot.timers.start_over({}, T)
    return bot


def run(bot, action, channel=None, focus=None, pause=None, penalty=None, limit=None):
    ask = NS(guild_id=G, guild=channel.guild if channel else None, response=NS(send_message=AsyncMock()))

    async def session():
        command = bot.tree.get_command("focus-room")
        await command.callback(ask, action, channel, focus, pause, penalty, limit)
        await bot.rooms.settle()

    asyncio.run(session())
    call = ask.response.send_message.call_args
    assert call.kwargs["ephemeral"] is True
    return call.args[0]


def test_setting_up_and_changing_a_room(bot, store, channel):
    reply = run(bot, "Set up", channel, 25, 5)
    assert store.focus_room(10) == FocusRoom(G, 10, 25, 5, 360, 3)
    assert "<#10>" in reply and "25" in reply and "0.1 points" in reply
    assert "needs" not in reply
    run(bot, "Set up", channel, penalty=0.5)
    assert store.focus_room(10) == FocusRoom(G, 10, 25, 5, 1800, 3)
    run(bot, "Set up", channel, penalty=0.0, limit=0)
    assert store.focus_room(10) == FocusRoom(G, 10, 25, 5, 0, 0)


@pytest.mark.parametrize(
    "options, reply",
    [
        ({}, "Choose the focus and break minutes too."),
        ({"focus": 25}, "Choose the focus and break minutes too."),
        ({"focus": 25, "pause": 5, "penalty": 0.25}, "Use steps of 0.1 for the penalty."),
        ({"focus": 25, "pause": 5, "limit": 1}, "Use 0 to turn the presence check off, or 2 to 10."),
    ],
)
def test_bad_options_change_nothing(bot, store, channel, options, reply):
    assert run(bot, "Set up", channel, **options) == reply
    assert store.focus_rooms() == []


def test_the_afk_channel_is_refused(bot, store, channel):
    channel.guild.afk_channel = NS(id=10)
    assert run(bot, "Set up", channel, 25, 5) == "The AFK channel can't be a focus room."
    assert store.focus_rooms() == []


@pytest.mark.parametrize("action", ["Set up", "Remove"])
def test_a_channel_is_needed(bot, action):
    assert run(bot, action) == "Choose a voice channel too."


def test_missing_permissions_are_named_but_the_room_is_saved(bot, store, channel):
    channel.permissions = discord.Permissions.none()
    reply = run(bot, "Set up", channel, 25, 5)
    for name in ("View Channel", "Connect", "Send Messages", "Move Members"):
        assert name in reply
    assert store.focus_room(10) is not None
    assert "Move Members" not in run(bot, "Set up", channel, limit=0)


def test_an_excluded_channel_is_pointed_out(bot, store, channel):
    store.exclude(G, 10)
    assert "excluded" in run(bot, "Set up", channel, 25, 5)


def test_people_already_in_the_room_start_and_removing_stops(bot, store, channel):
    bot.tracker.update(G, 1, VoiceState(G, 1, "Ayesha", 10, False, False), T)
    run(bot, "Set up", channel, 25, 5)
    assert channel.sent[0].content.startswith("**Focus**")
    reply = run(bot, "Remove", channel)
    assert "<#10>" in reply
    assert store.timers() == [] and store.focus_rooms() == [] and channel.deleted == [10001]


def test_removing_something_that_is_not_a_room(bot, channel):
    assert run(bot, "Remove", channel) == "<#10> isn't a focus room."


def test_the_list(bot, store):
    assert run(bot, "Show list") == "There are no focus rooms yet."
    store.set_focus_room(FocusRoom(G, 10, 25, 5))
    store.set_focus_room(FocusRoom(G, 11, 50, 10, 0, 0))
    reply = run(bot, "Show list")
    assert "<#10>: 25 min focus, 5 min break, 0.1 points per message, removed after 3 missed rounds" in reply
    assert "<#11>: 50 min focus, 10 min break, no texting penalty, no presence check" in reply


def test_a_long_list_fits(bot, store):
    for i in range(300):
        store.set_focus_room(FocusRoom(G, 10**18 + i, 180, 60))
    reply = run(bot, "Show list")
    assert len(reply) <= 2000 and "more" in reply


def test_what_discord_is_sent(bot):
    command = bot.tree.get_command("focus-room")
    assert command.guild_only and command.default_permissions == discord.Permissions(manage_guild=True)
    options = {o["name"]: o for o in command.to_dict(bot.tree)["options"]}
    assert set(options) == {"action", "channel", "focus", "break", "penalty", "presence_limit"}
    assert options["channel"]["channel_types"] == [discord.ChannelType.voice.value]
    ranges = {name: (options[name]["min_value"], options[name]["max_value"]) for name in list(options)[2:]}
    assert ranges == {"focus": (1, 180), "break": (1, 60), "penalty": (0, 1), "presence_limit": (0, 10)}
