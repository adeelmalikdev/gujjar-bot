import asyncio
import io
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import aiohttp
import discord
import pytest
from PIL import Image

from fakes import broken
from gujjarbot import boards
from gujjarbot import bot as bot_module
from gujjarbot.boards import CREDIBILITY, FOCUS, LeaderboardView, Photos, make_embed
from gujjarbot.bot import GujjarBot
from gujjarbot.periods import Period
from gujjarbot.store import VoiceState

G, H = 1, 3600
NOW = 1_800_000_000


@pytest.fixture
def bot(store, monkeypatch):
    monkeypatch.setattr(bot_module, "unix_now", lambda: NOW)
    return GujjarBot(store)


@pytest.fixture
def drawn(monkeypatch):
    """The boards that were drawn."""
    seen = []
    real = boards.draw
    monkeypatch.setattr(boards, "draw", lambda board: seen.append(board) or real(board))
    return seen


def interaction(user_id=1, name="Ayesha", files=True):
    guild = NS(id=G, get_member=lambda user_id: None, fetch_member=AsyncMock(side_effect=broken()))
    return NS(
        user=NS(id=user_id, display_name=name),
        guild_id=G,
        guild=guild,
        app_permissions=discord.Permissions(attach_files=files),
        response=NS(send_message=AsyncMock(), defer=AsyncMock(), is_done=lambda: False),
        followup=NS(send=AsyncMock()),
        edit_original_response=AsyncMock(),
        command=None,
    )


def earn(store, user, name, start, length, channel=10, camera=True):
    row = store.add_stretch(VoiceState(G, user, name, channel, camera, False), start)
    store.set_end([row], start + length)


def run(bot, name, ask, member=None):
    asyncio.run(bot.tree.get_command(name).callback(ask, member))
    return ask


def shown(ask):
    return ask.edit_original_response.call_args.kwargs


def highlighted(view):
    return [button.label for button in view.children if button.disabled]


def test_the_leaderboard_is_an_image_opening_on_this_week(bot, store, drawn):
    earn(store, 1, "Ayesha", NOW - 2 * H, 2 * H)
    earn(store, 2, "Bilal", NOW - 2 * H, H)
    store.add_texting(1, G, 10, 2, NOW - 60, False, 360)
    ask = run(bot, "credibility-points", interaction())
    ask.response.defer.assert_awaited_once()
    [file] = shown(ask)["attachments"]
    assert Image.open(io.BytesIO(file.fp.read())).format == "PNG"
    assert shown(ask)["embeds"] == []
    assert file.description == "Credibility Points, This week. 1. Ayesha 2.0, 2. Bilal 0.9"
    view = shown(ask)["view"]
    assert [b.label for b in view.children] == ["Today", "This week", "This month", "All time"]
    assert highlighted(view) == ["This week"]
    [board] = drawn
    assert (board.title, board.subtitle) == ("Credibility Points", "This week, penalties already taken off")
    assert [(r.rank, r.name, r.value, r.note) for r in board.rows] == [
        (1, "Ayesha", "2.0", ""),
        (2, "Bilal", "0.9", "−0.1 texting"),
    ]
    assert (board.viewer.rank, board.viewer.name, board.viewer.value) == (1, "Ayesha", "2.0")


def test_time_in_progress_counts(bot, drawn):
    bot.tracker.update(G, 1, VoiceState(G, 1, "Ayesha", 10, True, False), NOW - 2 * H)
    run(bot, "credibility-points", interaction())
    assert drawn[0].viewer.value == "2.0"


def test_the_focus_leaderboard(bot, store, drawn):
    store.add_round(G, 10, NOW - 2 * H, NOW - H)
    earn(store, 1, "Ayesha", NOW - 2 * H, H - 300, camera=False)
    ask = run(bot, "focus-time", interaction(5, "Adeel"))
    [board] = drawn
    assert (board.title, board.subtitle) == ("Focus Time", "This week, time in focus rooms")
    assert board.rows[0].value == "55m"
    assert (board.viewer.rank, board.viewer.value) == (None, "no focus time yet")
    assert "Focus Time" in shown(ask)["attachments"][0].description


@pytest.mark.parametrize(
    "seconds, text", [(18 * H + 1200, "18h 20m"), (15 * H + 300, "15h 05m"), (300, "5m"), (59, "under 1m")]
)
def test_how_focus_time_is_written(seconds, text):
    assert boards.duration(seconds) == text


def test_only_ten_rows_are_drawn(bot, store, drawn):
    for user in range(1, 13):
        earn(store, user, f"user{user}", NOW - H, H - user)
    run(bot, "credibility-points", interaction(12, "Twelve"))
    assert len(drawn[0].rows) == 10 and drawn[0].viewer.rank == 12


def test_without_permission_the_text_board_is_sent(bot, store, drawn):
    earn(store, 1, "Ayesha", NOW - 2 * H, 2 * H)
    sent = shown(run(bot, "credibility-points", interaction(files=False)))
    assert drawn == [] and sent["attachments"] == []
    assert sent["embeds"][0].title == "Credibility Points: This week"
    assert "Ayesha: #1, 2.0 pts" in sent["embeds"][0].description
    assert len(sent["view"].children) == 4


def test_a_drawing_error_falls_back_to_text(bot, store, monkeypatch, caplog):
    earn(store, 1, "Ayesha", NOW - 2 * H, 2 * H)
    monkeypatch.setattr(boards, "draw", lambda board: 1 / 0)
    sent = shown(run(bot, "credibility-points", interaction()))
    assert "2.0 pts" in sent["embeds"][0].description
    assert "Could not draw" in caplog.text


@pytest.mark.parametrize("error", [broken(), aiohttp.ClientError("reset"), TimeoutError()])
def test_an_image_that_cannot_be_sent_falls_back_to_text(bot, store, caplog, error):
    earn(store, 1, "Ayesha", NOW - 2 * H, 2 * H)
    ask = interaction()
    ask.edit_original_response.side_effect = [error, None]
    assert "2.0 pts" in shown(run(bot, "credibility-points", ask))["embeds"][0].description
    assert "Could not send the image" in caplog.text


@pytest.mark.parametrize(
    "command, text", [("credibility-points", "No points yet."), ("focus-time", "No focus time yet. Join a focus room")]
)
def test_an_empty_board_is_text(bot, drawn, command, text):
    sent = shown(run(bot, command, interaction()))
    assert drawn == [] and sent["embeds"][0].description.startswith(text)


def test_the_focus_text_board(bot, store):
    store.add_round(G, 10, NOW - 2 * H, NOW - H)
    earn(store, 1, "Ayesha", NOW - 2 * H, H)
    text = shown(run(bot, "focus-time", interaction(files=False)))["embeds"][0].description
    assert "1. Ayesha   1h 00m" in text and "Ayesha: #1, 1h 00m" in text
    text = shown(run(bot, "focus-time", interaction(5, "Adeel", files=False)))["embeds"][0].description
    assert "Adeel: no focus time yet" in text


# One person


def test_one_members_points_have_no_buttons(bot, store):
    earn(store, 2, "Bi*lal*", NOW - H, H)
    ask = run(bot, "credibility-points", interaction(), NS(id=2, display_name="Bi*lal*"))
    ask.response.defer.assert_awaited_once()
    sent = shown(ask)
    assert "view" not in sent
    assert sent["embed"].title == r"Credibility Points: Bi\*lal\*"
    assert all(period.value in sent["embed"].description for period in Period)


def test_one_members_focus_time(bot, store):
    store.add_round(G, 10, NOW - 2 * H, NOW - H)
    earn(store, 2, "Bilal", NOW - 2 * H, H)
    ask = run(bot, "focus-time", interaction(), NS(id=2, display_name="Bilal"))
    embed = shown(ask)["embed"]
    assert embed.title == "Focus Time: Bilal"
    lines = [line.split() for line in embed.description.splitlines()[1:-1]]
    assert lines[-1] == ["All", "time", "1h", "00m", "#1"]
    assert len(lines) == 4


# Buttons


def test_button_switches_the_period(bot, store, drawn):
    earn(store, 1, "Ayesha", 0, H)  # long before this week

    async def session():
        view = LeaderboardView(bot, CREDIBILITY, interaction())
        click = interaction()
        await view.children[3].callback(click)
        click.response.defer.assert_awaited_once()
        return click

    sent = shown(asyncio.run(session()))
    assert drawn[0].subtitle.startswith("All time")
    assert highlighted(sent["view"]) == ["All time"]


def test_quick_clicks_end_on_the_last_one(bot, store, monkeypatch):
    earn(store, 1, "Ayesha", NOW - H, H)
    monkeypatch.setattr(boards, "draw", lambda board: b"")

    async def session():
        view = LeaderboardView(bot, CREDIBILITY, interaction())
        clicks = [interaction() for _ in range(3)]
        await asyncio.gather(*(view.children[i].callback(click) for i, click in zip((0, 2, 3), clicks)))
        return view, clicks

    view, clicks = asyncio.run(session())
    assert highlighted(view) == ["All time"]
    assert clicks[2].edit_original_response.await_count == 1
    assert clicks[1].edit_original_response.await_count == 0


@pytest.mark.parametrize("kind, command", [(CREDIBILITY, "/credibility-points"), (FOCUS, "/focus-time")])
def test_other_people_cannot_use_the_buttons(bot, kind, command):
    async def session():
        view = LeaderboardView(bot, kind, interaction(user_id=1))
        assert await view.interaction_check(interaction(user_id=1))
        other = interaction(user_id=2)
        assert not await view.interaction_check(other)
        return other.response.send_message.call_args

    call = asyncio.run(session())
    assert call.args == (f"Run {command} to see your own.",)
    assert call.kwargs == {"ephemeral": True}


def test_buttons_go_away_using_the_latest_click(bot):
    # Discord stops accepting edits through an interaction after 15 minutes,
    # so the first one may be too old by the time the buttons expire.
    async def session():
        first, click = interaction(), interaction()
        view = LeaderboardView(bot, CREDIBILITY, first)
        assert view.timeout == 600
        await view.children[0].callback(click)
        await view.on_timeout()
        first.edit_original_response.assert_not_called()
        assert click.edit_original_response.await_args.kwargs == {"view": None}

    asyncio.run(session())


def test_button_errors_are_answered_even_after_a_reply(bot):
    ask = interaction()
    ask.response.is_done = lambda: True

    async def session():
        view = LeaderboardView(bot, CREDIBILITY, interaction())
        await view.on_error(ask, RuntimeError("boom"), view.children[0])

    asyncio.run(session())
    ask.followup.send.assert_awaited_once_with("Something went wrong. Please try again.", ephemeral=True)


def test_embed_uses_brand_colour_and_footer():
    embed = make_embed("Credibility Points: This week", "text")
    assert embed.title == "Credibility Points: This week"
    assert embed.colour.value == 0xC00D52
    assert embed.footer.text == "Cam on, parhai on."


# Profile photos


def someone(read):
    asset = NS(read=read)
    asset.replace = lambda **kwargs: asset
    return NS(display_avatar=asset)


def test_a_photo_is_downloaded_once():
    read = AsyncMock(return_value=b"photo")
    guild = NS(id=G, get_member=lambda user_id: someone(read))

    async def session():
        photos = Photos()
        return [await photos.get(guild, 1) for _ in range(2)]

    assert asyncio.run(session()) == [b"photo", b"photo"]
    read.assert_awaited_once()


def test_slow_and_failing_photos_are_skipped(monkeypatch):
    monkeypatch.setattr(boards, "PHOTO_TIMEOUT", 0.02)

    async def slow():
        await asyncio.sleep(5)

    async def session():
        photos = Photos()
        late = await photos.get(NS(id=G, get_member=lambda user_id: someone(slow)), 1)
        failed = await photos.get(NS(id=G, get_member=lambda u: someone(AsyncMock(side_effect=broken()))), 2)
        gone = NS(id=G, get_member=lambda user_id: None, fetch_member=AsyncMock(side_effect=broken()))
        return late, failed, await photos.get(gone, 3), await photos.get(None, 4)

    assert asyncio.run(session()) == (None, None, None, None)


def test_photos_do_not_pile_up(monkeypatch):
    monkeypatch.setattr(boards, "MOST_PHOTOS", 5)
    guild = NS(id=G, get_member=lambda user_id: someone(AsyncMock(return_value=b"photo")))

    async def session():
        photos = Photos()
        for user_id in range(20):
            await photos.get(guild, user_id)
        return len(photos._kept)

    assert asyncio.run(session()) == 5
