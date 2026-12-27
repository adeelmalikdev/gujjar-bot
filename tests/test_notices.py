import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import discord
import pytest

from fakes import G, FakeChannel
from gujjarbot import bot as bot_module
from gujjarbot import focus_discord
from gujjarbot.bot import GujjarBot
from gujjarbot.store import FocusRoom
from helpers import END, add

T = 1_000_000


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(focus_discord, "NOTICE_SECONDS", 0.1)
    monkeypatch.setattr(focus_discord, "EDIT_EVERY", 0.02)


@pytest.fixture
def channel():
    return FakeChannel()


@pytest.fixture
def bot(store, monkeypatch):
    monkeypatch.setattr(bot_module, "unix_now", lambda: T + 100)
    store.set_focus_room(FocusRoom(G, 10, 25, 5))
    store.add_round(G, 10, T, T + 1500)
    add(store, 0, 3600, camera=True)
    return GujjarBot(store)


class Message:
    """Has no readable text: looking at it fails the test."""

    def __init__(self, channel, number, sent_at=T + 50, is_bot=False, webhook=None, kind="default", guild=True):
        self.id, self.channel, self.webhook_id = number, channel, webhook
        self.author = NS(id=1, bot=is_bot)
        self.guild = channel.guild if guild else None
        self.type = discord.MessageType[kind]
        self.created_at = datetime.fromtimestamp(sent_at, timezone.utc)

    @property
    def content(self):
        raise AssertionError("the bot must not read messages")


def test_warning_stays_and_the_penalty_notice_goes_away(bot, store, channel):
    async def session():
        await bot.on_message(Message(channel, 1))
        await asyncio.sleep(0)
        await bot.on_message(Message(channel, 2))
        await asyncio.sleep(0.3)

    asyncio.run(session())
    assert [m.content for m in channel.sent] == [
        "<@1>, no texting during focus. This is your one warning today. From now on each message costs 0.1 points.",
        "<@1>, that cost 0.1 points. You have 0.9 points left.",
    ]
    assert channel.sent[1].allowed_mentions.users and not channel.sent[1].allowed_mentions.everyone
    assert channel.deleted == [10002]


def test_a_burst_is_charged_in_full_and_shows_one_notice(bot, store, channel):
    async def session():
        for number in range(1, 11):
            await bot.on_message(Message(channel, number))
            await asyncio.sleep(0)
        await asyncio.sleep(0.3)

    asyncio.run(session())
    assert store.balance(G, 1, END) == 3600 - 9 * 360
    assert len(channel.sent) == 2
    assert channel.edited == ["<@1>, that cost 0.1 points. You have 0.1 points left."]


def test_the_notice_lasts_from_the_latest_message(bot, channel):
    async def session():
        await bot.on_message(Message(channel, 1))
        await bot.on_message(Message(channel, 2))
        await asyncio.sleep(0.07)
        await bot.on_message(Message(channel, 3))
        await asyncio.sleep(0.07)
        assert channel.deleted == []
        await asyncio.sleep(0.2)

    asyncio.run(session())
    assert channel.deleted == [10002]


def test_at_zero(bot, store, channel):
    async def session():
        store.add_texting(500, G, 10, 1, T, False, 3600)
        await bot.on_message(Message(channel, 1))
        await bot.on_message(Message(channel, 2))
        await asyncio.sleep(0.01)

    asyncio.run(session())
    assert channel.sent[1].content == "<@1>, you're at 0 points. Please stop texting until the break."


@pytest.mark.parametrize(
    "extra",
    [{"is_bot": True}, {"webhook": 5}, {"kind": "pins_add"}, {"kind": "new_member"}, {"guild": False}, {"sent_at": T - 1}],
)
def test_other_messages_are_free(bot, channel, extra):
    async def session():
        await bot.on_message(Message(channel, 1, **extra))
        await asyncio.sleep(0.01)

    asyncio.run(session())
    assert channel.sent == []


def test_replies_count(bot, channel):
    async def session():
        await bot.on_message(Message(channel, 1, kind="reply"))
        await asyncio.sleep(0.01)

    asyncio.run(session())
    assert len(channel.sent) == 1


def test_a_failed_notice_keeps_the_penalty(bot, store, channel, caplog):
    async def session():
        await bot.on_message(Message(channel, 1))
        await asyncio.sleep(0.01)
        channel.fail_sends = 1
        await bot.on_message(Message(channel, 2))
        await asyncio.sleep(0.01)
        await bot.on_message(Message(channel, 3))  # a later notice still works
        await asyncio.sleep(0.01)

    asyncio.run(session())
    assert store.balance(G, 1, END) == 3600 - 720
    assert "Could not send" in caplog.text
    assert "0.8 points left" in channel.sent[-1].content


def test_closing_takes_down_notices(bot, channel, monkeypatch):
    monkeypatch.setattr(focus_discord, "NOTICE_SECONDS", 60)

    async def session():
        await bot.on_message(Message(channel, 1))
        await bot.on_message(Message(channel, 2))
        await asyncio.sleep(0.01)
        await bot.close()

    asyncio.run(session())
    assert channel.deleted == [10002]


def test_no_messages_are_kept_in_memory(bot):
    assert bot._connection.max_messages is None
