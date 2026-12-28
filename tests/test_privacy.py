import unittest
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock

import discord

from src.cogs.main.privacy import private_channel


class PrivacyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = Mock(id=1, owner_id=2, chunked=True, me=Item(id=3))
        self.channel = Mock(
            spec=discord.TextChannel, guild=self.guild, type=discord.ChannelType.text
        )
        self.guild.fetch_channel = AsyncMock(return_value=self.channel)
        self.channel.members = [
            Item(id=3),
            Item(id=4, guild_permissions=Item(administrator=False)),
            Item(id=5, guild_permissions=Item(administrator=True)),
        ]
        self.channel.permissions_for.side_effect = lambda obj: Item(
            view_channel=obj is not self.guild.default_role,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
        )

    async def test_recheck_access(self):
        self.assertIs(await private_channel(self.guild, 7, [4]), self.channel)
        self.channel.members.append(
            Item(id=8, guild_permissions=Item(administrator=False))
        )
        self.assertIsNone(await private_channel(self.guild, 7, [4]))
        self.assertEqual(self.guild.fetch_channel.await_count, 2)

    async def test_public_or_unverified(self):
        self.assertIsNone(await private_channel(self.guild, 7, [9]))
        self.guild.chunked = False
        self.assertIsNone(await private_channel(self.guild, 7, [4]))
        self.guild.chunked = True
        self.channel.permissions_for.side_effect = None
        self.channel.permissions_for.return_value = discord.Permissions.all()
        self.assertIsNone(await private_channel(self.guild, 7, [4]))
