"""The leaderboard commands, with their images and buttons."""

import asyncio
import io
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Optional

import aiohttp
import discord
from discord import app_commands

from .images import Board, Row, draw
from .periods import Period
from .render import TOP, duration, find, focus_member_text, focus_text, leaderboard_text, member_text

log = logging.getLogger(__name__)

RANI = 0xC00D52
FOOTER = "Cam on, parhai on."
SOMETHING_WRONG = "Something went wrong. Please try again."
BUTTON_SECONDS = 600
PHOTO_TIMEOUT = 3
PHOTO_KEPT_FOR = 86400
FAILURE_KEPT_FOR = 600
MOST_PHOTOS = 500


@dataclass(frozen=True)
class Kind:
    """What makes one leaderboard different from the other."""

    command: str
    title: str
    about: str
    nothing: str
    totals: Callable[[Any, int, Period], list]
    value: Callable[[Any], str]
    note: Callable[[Any], str]
    text: Callable[[list, int, str], str]


CREDIBILITY = Kind(
    command="credibility-points",
    title="Credibility Points",
    about="penalties already taken off",
    nothing="no points yet",
    totals=lambda bot, guild_id, period: bot.totals(guild_id, period),
    value=lambda total: f"{total.seconds / 3600:.1f}",
    note=lambda total: f"−{total.penalty_seconds / 3600:.1f} texting" if total.penalty_seconds else "",
    text=leaderboard_text,
)
FOCUS = Kind(
    command="focus-time",
    title="Focus Time",
    about="time in focus rooms",
    nothing="no focus time yet",
    totals=lambda bot, guild_id, period: bot.focus_totals(guild_id, period),
    value=lambda total: duration(total.seconds),
    note=lambda total: "",
    text=focus_text,
)


def make_embed(title: str, text: str) -> discord.Embed:
    return discord.Embed(title=title, description=text, colour=RANI).set_footer(text=FOOTER)


async def report_error(interaction: discord.Interaction, error: Exception) -> None:
    log.error("Command or button failed", exc_info=error)
    try:
        if interaction.response.is_done():
            await interaction.followup.send(SOMETHING_WRONG, ephemeral=True)
        else:
            await interaction.response.send_message(SOMETHING_WRONG, ephemeral=True)
    except discord.HTTPException:
        log.warning("Could not tell the member about the error", exc_info=True)


class Photos:
    """Profile photos, kept for a day so each board doesn't download them again."""

    def __init__(self):
        self._kept: dict[tuple[int, int], tuple[float, bytes | None]] = {}

    async def get(self, guild: discord.Guild | None, user_id: int) -> bytes | None:
        if guild is None:
            return None
        key, now = (guild.id, user_id), time.monotonic()
        until, photo = self._kept.get(key, (0, None))
        if now < until:
            return photo
        try:
            async with asyncio.timeout(PHOTO_TIMEOUT):
                member = guild.get_member(user_id) or await guild.fetch_member(user_id)
                photo = await member.display_avatar.replace(size=256, format="png").read()
        except (discord.DiscordException, aiohttp.ClientError, OSError, TimeoutError):
            log.info("No photo for member %d", user_id, exc_info=True)
            photo = None
        self._kept.pop(key, None)
        while len(self._kept) >= MOST_PHOTOS:
            del self._kept[next(iter(self._kept))]
        self._kept[key] = (now + (PHOTO_KEPT_FOR if photo else FAILURE_KEPT_FOR), photo)
        return photo


async def draw_board(
    bot, kind: Kind, interaction: discord.Interaction, period: Period, totals: list
) -> discord.File:
    viewer = interaction.user
    shown = totals[:TOP]
    ids = [total.user_id for total in shown] + [viewer.id]
    found = await asyncio.gather(*(bot.photos.get(interaction.guild, user_id) for user_id in dict.fromkeys(ids)))
    photos = dict(zip(dict.fromkeys(ids), found))
    rows = tuple(
        Row(rank, total.name, kind.value(total), kind.note(total), photos[total.user_id])
        for rank, total in enumerate(shown, 1)
    )
    rank, own = find(totals, viewer.id)
    mine = Row(rank, viewer.display_name, kind.value(own) if own else kind.nothing, photo=photos[viewer.id])
    board = Board(kind.title, f"{period.value}, {kind.about}", rows, mine)
    image = await asyncio.to_thread(draw, board)
    top = ", ".join(f"{row.rank}. {row.name} {row.value}" for row in rows[:3])
    description = f"{kind.title}, {period.value}. {top}"[:1024]
    return discord.File(io.BytesIO(image), "leaderboard.png", description=description)


async def show_board(
    bot, kind: Kind, interaction: discord.Interaction, period: Period, view: discord.ui.View
) -> None:
    """Fill in the reply with an image, or with text if that isn't possible."""
    totals = kind.totals(bot, interaction.guild_id, period)
    if totals and interaction.app_permissions.attach_files:
        file = None
        try:
            file = await draw_board(bot, kind, interaction, period, totals)
        except Exception:  # whatever went wrong, the text board still works
            log.exception("Could not draw the leaderboard")
        if file is not None:
            try:
                await interaction.edit_original_response(embeds=[], attachments=[file], view=view)
                return
            except (discord.HTTPException, aiohttp.ClientError, OSError, TimeoutError):
                log.warning("Could not send the image", exc_info=True)
    text = kind.text(totals, interaction.user.id, interaction.user.display_name)
    embed = make_embed(f"{kind.title}: {period.value}", text)
    await interaction.edit_original_response(embeds=[embed], attachments=[], view=view)


class PeriodButton(discord.ui.Button["LeaderboardView"]):
    def __init__(self, period: Period):
        super().__init__(label=period.value)
        self.period = period

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.view.show(interaction, self.period)


class LeaderboardView(discord.ui.View):
    """The period buttons. Only the person who ran the command can use them."""

    def __init__(self, bot, kind: Kind, interaction: discord.Interaction):
        super().__init__(timeout=BUTTON_SECONDS)
        self.bot = bot
        self.kind = kind
        self.owner_id = interaction.user.id
        self.latest = interaction
        self._wanted = Period.WEEK
        self._busy = asyncio.Lock()
        for period in Period:
            self.add_item(PeriodButton(period))
        self._mark(Period.WEEK)

    def _mark(self, current: Period) -> None:
        for button in self.children:
            button.disabled = button.period is current
            button.style = discord.ButtonStyle.primary if button.disabled else discord.ButtonStyle.secondary

    async def show(self, interaction: discord.Interaction, period: Period) -> None:
        self._wanted = period
        await interaction.response.defer()
        self.latest = interaction
        async with self._busy:
            if self._wanted is not period:  # another button was pressed in the meantime
                return
            self._mark(period)
            await show_board(self.bot, self.kind, interaction, period, self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(f"Run /{self.kind.command} to see your own.", ephemeral=True)
        return False

    async def on_timeout(self) -> None:
        # An interaction can edit its message for only 15 minutes, so use the newest.
        try:
            await self.latest.edit_original_response(view=None)
        except discord.HTTPException:
            log.info("Could not remove old buttons. The message may be deleted.")

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item) -> None:
        await report_error(interaction, error)


def add_board_commands(bot) -> None:
    async def open_board(interaction: discord.Interaction, kind: Kind) -> None:
        await interaction.response.defer()
        await show_board(bot, kind, interaction, Period.WEEK, LeaderboardView(bot, kind, interaction))

    async def show_member(interaction: discord.Interaction, kind: Kind, member: discord.User, text: Callable) -> None:
        await interaction.response.defer()
        by_period = {period: kind.totals(bot, interaction.guild_id, period) for period in Period}
        title = f"{kind.title}: {discord.utils.escape_markdown(member.display_name)}"
        await interaction.edit_original_response(embed=make_embed(title, text(member.id, by_period)))

    @bot.tree.command(name=CREDIBILITY.command, description="See who has studied most with camera or screen on")
    @app_commands.describe(member="Show one person's points instead of the leaderboard")
    @app_commands.guild_only()
    @app_commands.allowed_installs(guilds=True, users=False)
    async def credibility_points(interaction: discord.Interaction, member: Optional[discord.User] = None):
        if member is None:
            await open_board(interaction, CREDIBILITY)
        else:
            await show_member(interaction, CREDIBILITY, member, member_text)

    @bot.tree.command(name=FOCUS.command, description="See who has spent the most time in focus rooms")
    @app_commands.describe(member="Show one person's focus time instead of the leaderboard")
    @app_commands.guild_only()
    @app_commands.allowed_installs(guilds=True, users=False)
    async def focus_time(interaction: discord.Interaction, member: Optional[discord.User] = None):
        if member is None:
            await open_board(interaction, FOCUS)
        else:
            await show_member(interaction, FOCUS, member, focus_member_text)
