"""Stand-ins for the parts of Discord the focus rooms use."""

from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import discord

G = 1


def broken():
    return discord.HTTPException(NS(status=500, reason="broken"), "broken")


class FakeChannel:
    """A voice channel that remembers what was sent and deleted."""

    def __init__(self, channel_id=10, missing=()):
        self.id = channel_id
        self.mention = f"<#{channel_id}>"
        self.sent, self.deleted, self.edited = [], [], []
        self.fail_sends = 0
        self.members = {}
        self.permissions = discord.Permissions.all()
        self.permissions.update(**{name: False for name in missing})
        self.guild = NS(id=G, me=NS(id=999), afk_channel=None, get_member=self.members.get)
        self.guild.fetch_member = AsyncMock(side_effect=broken())

    def permissions_for(self, who):
        assert who is self.guild.me
        return self.permissions

    async def send(self, content, **kwargs):
        if self.fail_sends:
            self.fail_sends -= 1
            raise broken()
        self.sent.append(NS(content=content, **kwargs))
        return self.get_partial_message(1000 * self.id + len(self.sent))

    def get_partial_message(self, message_id):
        async def delete():
            self.deleted.append(message_id)

        async def edit(content, **kwargs):
            self.edited.append(content)

        return NS(id=message_id, delete=delete, edit=edit)

    def add_member(self, user_id, in_channel=None):
        voice = NS(channel=NS(id=in_channel or self.id))
        self.members[user_id] = NS(id=user_id, voice=voice, move_to=AsyncMock())
        return self.members[user_id]
