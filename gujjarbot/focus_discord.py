import asyncio
import logging
from collections import defaultdict
from collections.abc import Coroutine, Iterable
from dataclasses import dataclass, replace
from typing import Literal, Optional

import aiohttp
import discord
from discord import app_commands

from .focus import Event, PhaseStarted, TimerStopped
from .store import FocusRoom
from .texting import Charged, Warned

log = logging.getLogger(__name__)

DISCORD_ERRORS = (discord.HTTPException, aiohttp.ClientError, OSError, TimeoutError)
ONLY_PEOPLE = discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=False)
# Together these keep the longest message under Discord's 2,000 characters.
MOST_PEOPLE = 30
MOST_NAMED = 20
CLOSING_SECONDS = 5
NOTICE_SECONDS = 30
EDIT_EVERY = 2
MOST_LISTED = 15


def points_text(seconds: int) -> str:
    """0.1 points, 1 point or 0.05 points."""
    points = seconds / 3600
    if 0 < points < 0.1:
        number = f"{max(points, 0.01):.2f}"
    else:
        number = f"{points:.1f}".removesuffix(".0")
    return f"{number} point" if number == "1" else f"{number} points"


def _mentions(people: Iterable[int], separator: str, most: int) -> str:
    ids = sorted(people)
    text = separator.join(f"<@{user_id}>" for user_id in ids[:most])
    return f"{text} and {len(ids) - most} more" if len(ids) > most else text


def round_text(event: PhaseStarted, room: FocusRoom, penalised: bool, can_remove: bool) -> str:
    name = "Focus" if event.focus else "Break"
    people = _mentions(event.people - event.removed, " ", MOST_PEOPLE)
    lines = [f"**{name}** until <t:{event.end}:t> (<t:{event.end}:R>). {people}".rstrip()]
    warned = _mentions(event.warned, ", ", MOST_NAMED)
    removal = " and you'll be removed from the channel" if can_remove else ""
    if event.focus:
        if penalised:
            lines.append(f"No texting: each message costs {points_text(room.penalty_seconds)} after one warning.")
        if room.presence_limit:
            lines.append("Press **Present** once before the round ends.")
        if warned:
            missed = "1 round" if room.presence_limit == 2 else f"{room.presence_limit - 1} rounds in a row"
            ending = f"Miss this one{removal}." if can_remove else "Please press Present this time."
            lines.append(f"{warned}, you've missed {missed}. {ending}")
    elif warned:
        ending = f"Miss the next focus round too{removal}." if can_remove else "Please press it next round."
        lines.append(f"{warned}, you didn't press Present. {ending}")
    if event.removed:
        gone = _mentions(event.removed, ", ", MOST_NAMED)
        missed = f"{room.presence_limit} rounds in a row"
        if can_remove:
            verb = "was" if len(event.removed) == 1 else "were"
            lines.append(f"{gone} {verb} removed for missing {missed}. You can rejoin any time.")
        else:
            lines.append(f"{gone} missed {missed}.")
    return "\n".join(lines)


def texting_text(user_id: int, result: Warned | Charged) -> str:
    if isinstance(result, Warned):
        return (
            f"<@{user_id}>, no texting during focus. This is your one warning today. "
            f"From now on each message costs {points_text(result.penalty_seconds)}."
        )
    if not result.seconds:
        return f"<@{user_id}>, you're at 0 points. Please stop texting until the break."
    return f"<@{user_id}>, that cost {points_text(result.seconds)}. You have {points_text(result.left)} left."


class PresentView(discord.ui.View):
    """The Present button. It has no memory, so it keeps working after a restart."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Present", style=discord.ButtonStyle.success, custom_id="focus-present")
    async def mark(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot, channel_id, user_id = interaction.client, interaction.channel_id, interaction.user.id
        if bot.timers.present(channel_id, user_id):
            reply = "You're marked present."
        elif user_id not in bot.tracker.people(interaction.guild_id).get(channel_id, ()):
            reply = "Join the voice channel first."
        else:
            reply = "There's no focus round to mark right now."
        await interaction.response.send_message(reply, ephemeral=True)


class Rooms:
    """Shows in Discord what the focus timers decide."""

    def __init__(self, bot):
        self._bot = bot
        self._locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)  # by channel, to keep order
        self._views: dict[int, PresentView] = {}
        self._tasks: set[asyncio.Task] = set()

    def sync(self, guild_id: int, now: int) -> None:
        """Tell the timers who is in voice in one server."""
        self.show(self._bot.timers.set_people(guild_id, self._bot.tracker.people(guild_id), now))

    def show(self, events: list[Event]) -> None:
        """Handle events in the background, so voice updates never wait for Discord."""
        if events:
            self._start(self.handle(events))

    def _start(self, work: Coroutine) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def settle(self) -> None:
        """Wait a moment for background work to finish."""
        if self._tasks:
            await asyncio.wait(self._tasks, timeout=CLOSING_SECONDS)

    async def handle(self, events: list[Event]) -> None:
        await asyncio.gather(*(self._handle(event) for event in events))

    async def _handle(self, event: Event) -> None:
        async with self._locks[event.channel_id]:
            try:
                await self._show(event)
            except Exception:  # one room's trouble must not reach the others
                log.exception("Could not show the timer in channel %d", event.channel_id)

    async def _show(self, event: Event) -> None:
        channel = self._bot.get_channel(event.channel_id)
        await self._clear(event.channel_id, channel)
        room = self._bot.store.focus_room(event.channel_id)
        if channel is None or room is None or isinstance(event, TimerStopped):
            return
        can_remove = channel.permissions_for(channel.guild.me).move_members
        await self._post(channel, event, room, can_remove)
        if can_remove:
            for user_id in sorted(event.removed):
                await self._remove(channel, user_id)

    async def _clear(self, channel_id: int, channel: discord.VoiceChannel | None) -> None:
        """Take down the last round's message."""
        view = self._views.pop(channel_id, None)
        if view is not None:
            view.stop()
        message_id = self._bot.store.round_message(channel_id)
        if message_id is None:
            return
        self._bot.store.set_round_message(channel_id, None)
        if channel is None:
            return
        try:
            await channel.get_partial_message(message_id).delete()
        except discord.NotFound:
            pass
        except DISCORD_ERRORS:
            log.warning("Could not delete the old message in channel %d", channel_id, exc_info=True)

    async def _post(self, channel: discord.VoiceChannel, event: PhaseStarted, room: FocusRoom, can_remove: bool):
        excluded = channel.id in self._bot.store.excluded(room.guild_id)
        text = round_text(event, room, bool(room.penalty_seconds) and not excluded, can_remove)
        view = PresentView() if event.focus and room.presence_limit else None
        try:
            message = await channel.send(text, view=view, allowed_mentions=ONLY_PEOPLE)
        except DISCORD_ERRORS:
            log.warning("Could not post in channel %d", channel.id, exc_info=True)
            return
        self._bot.store.set_round_message(channel.id, message.id)
        if view is not None:
            self._views[channel.id] = view
            self._bot.timers.asked(channel.id, event.end)

    async def _remove(self, channel: discord.VoiceChannel, user_id: int) -> None:
        try:
            member = channel.guild.get_member(user_id) or await channel.guild.fetch_member(user_id)
            if member.voice and member.voice.channel and member.voice.channel.id == channel.id:
                await member.move_to(None, reason="Missed too many focus rounds in a row")
        except DISCORD_ERRORS:
            log.warning("Could not remove member %d from channel %d", user_id, channel.id, exc_info=True)


@dataclass
class _Notice:
    text: str
    until: float


class Notices:
    """Tells people what texting cost them, with one short-lived message each."""

    def __init__(self):
        self._notices: dict[tuple[int, int], _Notice] = {}  # by channel and member
        self._tasks: set[asyncio.Task] = set()

    def warn(self, channel: discord.abc.Messageable, text: str) -> None:
        """Send a message that stays."""
        self._start(self._send(channel, text))

    def show(self, channel: discord.abc.Messageable, user_id: int, text: str) -> None:
        """Show this for a while, in place of the member's last notice if it's still up."""
        until = asyncio.get_running_loop().time() + NOTICE_SECONDS
        notice = self._notices.get((channel.id, user_id))
        if notice is not None:
            notice.text, notice.until = text, until
            return
        notice = self._notices[channel.id, user_id] = _Notice(text, until)
        self._start(self._run(channel, user_id, notice))

    async def close(self) -> None:
        """Take down every notice now."""
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.wait(self._tasks, timeout=CLOSING_SECONDS)

    def _start(self, work: Coroutine) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send(self, channel: discord.abc.Messageable, text: str) -> discord.Message | None:
        try:
            return await channel.send(text, allowed_mentions=ONLY_PEOPLE)
        except DISCORD_ERRORS:
            log.warning("Could not send a notice in channel %d", channel.id, exc_info=True)
            return None

    async def _run(self, channel: discord.abc.Messageable, user_id: int, notice: _Notice) -> None:
        message = None
        try:
            shown = notice.text
            message = await self._send(channel, shown)
            while message and (left := notice.until - asyncio.get_running_loop().time()) > 0:
                await asyncio.sleep(min(left, EDIT_EVERY))
                if notice.text != shown:
                    shown = notice.text
                    await self._edit(message, shown)
        finally:
            del self._notices[channel.id, user_id]  # first, so the next message gets a new notice
            if message:
                await self._delete(message)

    async def _edit(self, message: discord.Message, text: str) -> None:
        try:
            await message.edit(content=text, allowed_mentions=ONLY_PEOPLE)
        except DISCORD_ERRORS:
            log.warning("Could not update a notice", exc_info=True)

    async def _delete(self, message: discord.Message) -> None:
        try:
            await message.delete()
        except discord.NotFound:
            pass
        except DISCORD_ERRORS:
            log.warning("Could not delete a notice", exc_info=True)


def add_focus_commands(bot) -> None:
    @bot.tree.command(name="focus-room", description="Set up a pomodoro timer in a voice channel")
    @app_commands.describe(
        action="What to do",
        channel="The voice channel",
        focus="Minutes of focus in each round",
        break_minutes="Minutes of break after each round",
        penalty="Points lost for each message during focus, after one warning. 0 for none",
        presence_limit="Missed rounds in a row before someone is removed. 0 turns the check off",
    )
    @app_commands.rename(break_minutes="break")
    @app_commands.guild_only()
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.default_permissions(manage_guild=True)
    async def focus_room(
        interaction: discord.Interaction,
        action: Literal["Set up", "Remove", "Show list"],
        channel: Optional[discord.VoiceChannel] = None,
        focus: Optional[app_commands.Range[int, 1, 180]] = None,
        break_minutes: Optional[app_commands.Range[int, 1, 60]] = None,
        penalty: Optional[app_commands.Range[float, 0, 1]] = None,
        presence_limit: Optional[app_commands.Range[int, 0, 10]] = None,
    ):
        if action == "Show list":
            reply = _room_list(bot.store.focus_rooms(interaction.guild_id))
        elif channel is None:
            reply = "Choose a voice channel too."
        elif action == "Remove":
            reply = _remove_room(bot, channel)
        else:
            reply = _set_up_room(bot, channel, focus, break_minutes, penalty, presence_limit)
        await interaction.response.send_message(reply, ephemeral=True)


def _set_up_room(
    bot,
    channel: discord.VoiceChannel,
    focus: int | None,
    break_minutes: int | None,
    penalty: float | None,
    presence_limit: int | None,
) -> str:
    """Set up or change a room. Options left out keep their current value."""
    if channel.guild.afk_channel and channel.guild.afk_channel.id == channel.id:
        return "The AFK channel can't be a focus room."
    room = bot.store.focus_room(channel.id)
    if room is None:
        if focus is None or break_minutes is None:
            return "Choose the focus and break minutes too."
        room = FocusRoom(channel.guild.id, channel.id, focus, break_minutes)
    changes = {"focus_minutes": focus, "break_minutes": break_minutes, "presence_limit": presence_limit}
    if penalty is not None:
        if abs(penalty * 10 - round(penalty * 10)) > 1e-6:
            return "Use steps of 0.1 for the penalty."
        changes["penalty_seconds"] = round(penalty * 10) * 360
    if presence_limit == 1:
        return "Use 0 to turn the presence check off, or 2 to 10."
    room = replace(room, **{name: value for name, value in changes.items() if value is not None})
    bot.store.set_focus_room(room)
    bot.rooms.sync(channel.guild.id, bot.now())
    lines = [f"Focus room set. {_room_line(room)}.", "New times apply from the next round."]
    if room.penalty_seconds and channel.id in bot.store.excluded(channel.guild.id):
        lines.append("Texting is free here for now, because this channel is excluded from credibility points.")
    missing = _missing_permissions(channel, room)
    if missing:
        lines.append(f"I still need these permissions in that channel: {', '.join(missing)}.")
    return "\n".join(lines)


def _remove_room(bot, channel: discord.VoiceChannel) -> str:
    if bot.store.focus_room(channel.id) is None:
        return f"{channel.mention} isn't a focus room."
    bot.rooms.show(bot.timers.remove_room(channel.id, bot.now()))
    return f"{channel.mention} is no longer a focus room. Focus time and penalties so far are kept."


def _missing_permissions(channel: discord.VoiceChannel, room: FocusRoom) -> list[str]:
    needed = {"view_channel": "View Channel", "connect": "Connect", "send_messages": "Send Messages"}
    if room.presence_limit:
        needed["move_members"] = "Move Members"
    granted = channel.permissions_for(channel.guild.me)
    return [label for name, label in needed.items() if not getattr(granted, name)]


def _room_line(room: FocusRoom) -> str:
    cost = f"{points_text(room.penalty_seconds)} per message" if room.penalty_seconds else "no texting penalty"
    limit = room.presence_limit
    presence = f"removed after {limit} missed rounds" if limit else "no presence check"
    times = f"{room.focus_minutes} min focus, {room.break_minutes} min break"
    return f"<#{room.channel_id}>: {times}, {cost}, {presence}"


def _room_list(rooms: list[FocusRoom]) -> str:
    if not rooms:
        return "There are no focus rooms yet."
    lines = [_room_line(room) for room in rooms[:MOST_LISTED]]
    if len(rooms) > MOST_LISTED:
        lines.append(f"and {len(rooms) - MOST_LISTED} more")
    return "\n".join(lines)
