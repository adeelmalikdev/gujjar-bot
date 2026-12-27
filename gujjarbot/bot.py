import logging
import time
from typing import Literal, Optional, Union

import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks

from .focus import FocusTimers
from .focus_discord import Notices, PresentView, Rooms, add_focus_commands, texting_text
from .periods import Period, period_start
from .render import leaderboard_text, member_text
from .store import Store, Total, VoiceState
from .texting import Warned, judge
from .tracker import Tracker

log = logging.getLogger(__name__)

RANI = 0xC00D52
FOOTER = "Cam on, parhai on."
SOMETHING_WRONG = "Something went wrong. Please try again."
BUTTON_SECONDS = 600
LIST_LENGTH = 50
LOOKUP_ERRORS = (discord.HTTPException, aiohttp.ClientError, OSError, TimeoutError)


def unix_now() -> int:
    return int(time.time())


def to_state(
    guild_id: int, user_id: int, name: str, is_bot: bool, voice: discord.VoiceState, afk_channel_id: int | None
) -> VoiceState | None:
    """What to track for this member, or None if nothing."""
    if is_bot or voice.channel is None or voice.channel.id == afk_channel_id:
        return None
    return VoiceState(guild_id, user_id, name, voice.channel.id, voice.self_video, voice.self_stream)


def make_embed(heading: str, text: str) -> discord.Embed:
    embed = discord.Embed(title=f"Credibility Points: {heading}", description=text, colour=RANI)
    return embed.set_footer(text=FOOTER)


async def report_error(interaction: discord.Interaction, error: Exception) -> None:
    log.error("Command or button failed", exc_info=error)
    try:
        if interaction.response.is_done():
            await interaction.followup.send(SOMETHING_WRONG, ephemeral=True)
        else:
            await interaction.response.send_message(SOMETHING_WRONG, ephemeral=True)
    except discord.HTTPException:
        log.warning("Could not tell the member about the error", exc_info=True)


class Tree(app_commands.CommandTree):
    async def on_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        await report_error(interaction, error)


class GujjarBot(discord.Client):
    def __init__(self, store: Store):
        intents = discord.Intents.none()
        intents.guilds = True
        intents.voice_states = True
        intents.guild_messages = True  # who posted and where, not what they wrote
        super().__init__(intents=intents, max_messages=None)
        self.store = store
        self.tracker = Tracker(store)
        self.timers = FocusTimers(store)
        self.rooms = Rooms(self)
        self.notices = Notices()
        self.tree = Tree(self)
        self.connected = False
        add_commands(self)
        add_focus_commands(self)

    def now(self) -> int:
        return unix_now()

    # Startup and shutdown

    async def setup_hook(self) -> None:
        self.add_view(PresentView())
        await self.tree.sync()
        self.save_every_minute.start()
        self.tick_timers.start()

    async def close(self) -> None:
        self.save_every_minute.cancel()
        self.tick_timers.cancel()
        self._save()
        await self.rooms.settle()
        await self.notices.close()
        await super().close()

    @tasks.loop(seconds=60)
    async def save_every_minute(self) -> None:
        self._save()

    def _save(self) -> None:
        try:
            self.tracker.save(unix_now())
        except Exception:  # an error here would stop the loop, or the shutdown, halfway
            log.exception("Could not save")

    @tasks.loop(seconds=1)
    async def tick_timers(self) -> None:
        try:
            self.rooms.show(self.timers.tick(unix_now()))
        except Exception:  # an error here would stop the loop
            log.exception("Could not run the timers")

    def _restart_timers(self) -> None:
        guild_ids = {room.guild_id for room in self.store.focus_rooms()}
        people = {guild_id: self.tracker.people(guild_id) for guild_id in guild_ids}
        self.rooms.show(self.timers.start_over(people, unix_now(), self.connected))

    # Events

    async def on_connect(self) -> None:
        self.connected = True

    async def on_ready(self) -> None:
        guilds = list(self.guilds)
        fetched = {guild.id: await self._fetch_missing(guild) for guild in guilds}
        # No awaits from here on, so nobody can move while the states are read.
        states = [state for guild in guilds for state in self._read_voice(guild, fetched[guild.id])]
        self.tracker.start_over(states, unix_now(), self.connected)
        self._restart_timers()
        log.info("Ready in %d servers, with %d members in voice", len(guilds), len(states))

    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        guild = member.guild
        state = to_state(guild.id, member.id, member.display_name, member.bot, after, _afk_id(guild))
        self.tracker.update(guild.id, member.id, state, unix_now())
        self.rooms.sync(guild.id, unix_now())

    async def on_disconnect(self) -> None:
        self.connected = False
        self.tracker.pause(unix_now())
        self.timers.pause(unix_now())

    async def on_resumed(self) -> None:
        self.connected = True
        self.tracker.resume(unix_now())
        self._restart_timers()

    async def on_guild_available(self, guild: discord.Guild) -> None:
        fetched = await self._fetch_missing(guild)
        self.tracker.start_guild(guild.id, self._read_voice(guild, fetched), unix_now())
        self.rooms.sync(guild.id, unix_now())

    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self.on_guild_available(guild)

    async def on_guild_update(self, before: discord.Guild, after: discord.Guild) -> None:
        if _afk_id(before) != _afk_id(after):
            await self.on_guild_available(after)

    async def on_guild_unavailable(self, guild: discord.Guild) -> None:
        self.tracker.stop_guild(guild.id, unix_now())
        self.rooms.sync(guild.id, unix_now())

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        self.tracker.stop_guild(guild.id, unix_now())
        self.rooms.sync(guild.id, unix_now())

    async def on_message(self, message: discord.Message) -> None:
        # Never read what a message says, only who sent it, where and when.
        if message.guild is None or message.author.bot or message.webhook_id is not None:
            return
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return
        channel, user_id, now = message.channel, message.author.id, unix_now()
        if self.store.focus_room(channel.id) is None:
            return
        self.tracker.save(now)
        sent_at = int(message.created_at.timestamp())
        result = judge(self.store, message.guild.id, channel.id, user_id, message.id, sent_at, now)
        if isinstance(result, Warned):
            self.notices.warn(channel, texting_text(user_id, result))
        elif result is not None:
            self.notices.show(channel, user_id, texting_text(user_id, result))

    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        self.rooms.show(self.timers.remove_room(channel.id, unix_now()))

    async def _fetch_missing(self, guild: discord.Guild) -> dict[int, discord.Member]:
        """Members in voice whom discord.py hasn't cached, by id."""
        missing = [user_id for user_id in _voices(guild) if guild.get_member(user_id) is None]
        fetched = {}
        for user_id in missing:
            try:
                fetched[user_id] = await guild.fetch_member(user_id)
            except LOOKUP_ERRORS:
                log.warning("Could not look up member %d in server %d", user_id, guild.id, exc_info=True)
        return fetched

    def _read_voice(self, guild: discord.Guild, fetched: dict[int, discord.Member]) -> list[VoiceState]:
        states = []
        for user_id, voice in _voices(guild).items():
            member = guild.get_member(user_id) or fetched.get(user_id)
            if member is not None:
                states.append(to_state(guild.id, user_id, member.display_name, member.bot, voice, _afk_id(guild)))
        return [state for state in states if state is not None]

    # Reading points

    def totals(self, guild_id: int, period: Period) -> list[Total]:
        """Totals up to this moment, including sessions still in progress."""
        now = unix_now()
        self.tracker.save(now)
        return self.store.totals(guild_id, period_start(period, now), now)

    def leaderboard(self, guild_id: int, period: Period, viewer: discord.abc.User) -> discord.Embed:
        totals = self.totals(guild_id, period)
        return make_embed(period.value, leaderboard_text(totals, viewer.id, viewer.display_name))


def _afk_id(guild: discord.Guild) -> int | None:
    return guild.afk_channel.id if guild.afk_channel else None


def _voices(guild: discord.Guild) -> dict[int, discord.VoiceState]:
    voices = {}
    for channel in [*guild.voice_channels, *guild.stage_channels]:
        voices.update(channel.voice_states)
    return voices


class PeriodButton(discord.ui.Button["LeaderboardView"]):
    def __init__(self, period: Period):
        super().__init__(label=period.value)
        self.period = period

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.view.show(interaction, self.period)


class LeaderboardView(discord.ui.View):
    """The period buttons. Only the person who ran the command can use them."""

    def __init__(self, bot: GujjarBot, interaction: discord.Interaction):
        super().__init__(timeout=BUTTON_SECONDS)
        self.bot = bot
        self.owner_id = interaction.user.id
        self.latest = interaction
        for period in Period:
            self.add_item(PeriodButton(period))
        self._mark(Period.WEEK)

    def _mark(self, current: Period) -> None:
        for button in self.children:
            button.disabled = button.period is current
            button.style = discord.ButtonStyle.primary if button.disabled else discord.ButtonStyle.secondary

    async def show(self, interaction: discord.Interaction, period: Period) -> None:
        embed = self.bot.leaderboard(interaction.guild_id, period, interaction.user)
        self._mark(period)
        await interaction.response.edit_message(embed=embed, view=self)
        self.latest = interaction

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message("Run /credibility-points to see your own.", ephemeral=True)
        return False

    async def on_timeout(self) -> None:
        # An interaction can edit its message for only 15 minutes, so use the newest.
        try:
            await self.latest.edit_original_response(view=None)
        except discord.HTTPException:
            log.info("Could not remove old buttons. The message may be deleted.")

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item) -> None:
        await report_error(interaction, error)


def add_commands(bot: GujjarBot) -> None:
    @bot.tree.command(name="credibility-points", description="See who has studied most with camera or screen on")
    @app_commands.describe(member="Show one person's points instead of the leaderboard")
    @app_commands.guild_only()
    @app_commands.allowed_installs(guilds=True, users=False)
    async def credibility_points(interaction: discord.Interaction, member: Optional[discord.User] = None):
        if member is None:
            embed = bot.leaderboard(interaction.guild_id, Period.WEEK, interaction.user)
            await interaction.response.send_message(embed=embed, view=LeaderboardView(bot, interaction))
            return
        by_period = {period: bot.totals(interaction.guild_id, period) for period in Period}
        heading = discord.utils.escape_markdown(member.display_name)
        await interaction.response.send_message(embed=make_embed(heading, member_text(member.id, by_period)))

    @bot.tree.command(name="credibility-channels", description="Choose which voice channels earn points")
    @app_commands.describe(action="What to do", channel="The voice channel to exclude or count again")
    @app_commands.guild_only()
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.default_permissions(manage_guild=True)
    async def credibility_channels(
        interaction: discord.Interaction,
        action: Literal["Exclude", "Count again", "Show list"],
        channel: Optional[Union[discord.VoiceChannel, discord.StageChannel]] = None,
    ):
        guild_id = interaction.guild_id
        if action == "Show list":
            reply = _excluded_list(bot.store.excluded(guild_id))
        elif channel is None:
            reply = "Choose a voice channel too."
        elif action == "Exclude":
            bot.store.exclude(guild_id, channel.id)
            reply = f"{channel.mention} no longer earns points. Its past hours don't count either."
        else:
            bot.store.include(guild_id, channel.id)
            reply = f"{channel.mention} earns points again, and its past hours count too."
        await interaction.response.send_message(reply, ephemeral=True)


def _excluded_list(channel_ids: set[int]) -> str:
    if not channel_ids:
        return "Every voice channel earns points, except the AFK channel."
    shown = sorted(channel_ids)[:LIST_LENGTH]
    lines = ["These channels don't earn points:", *(f"<#{channel_id}>" for channel_id in shown)]
    if len(channel_ids) > LIST_LENGTH:
        lines.append(f"and {len(channel_ids) - LIST_LENGTH} more")
    return "\n".join(lines)
