import unittest
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock, patch

import discord
from beanie import PydanticObjectId
from pymongo.errors import PyMongoError

from src.cogs.main.tickets import _open_ticket
from src.database.models import ServerConfig, Ticket


class NotificationCreationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = Mock(id=1, default_role=Mock(), me=Mock(), create_text_channel=AsyncMock())
        self.author = Mock(spec=discord.Member, id=2)
        self.category = Mock(spec=discord.CategoryChannel, id=3)
        self.mods = Mock(spec=discord.TextChannel, id=4)
        self.notice = self.mods.send.return_value
        self.notice.id = 5
        self.channel = self.guild.create_text_channel.return_value
        self.channel.id = 6
        self.channel.send.return_value.id = 7
        self.ticket = Ticket.model_construct(
            id=PydanticObjectId(), guild_id=1, author_id=2, short_id="t123",
            title="Test", description="Details", status="Opened",
        )
        self.model = self.enterContext(patch.object(Ticket, "create_ticket", return_value=self.ticket))
        self.set_channel = self.enterContext(patch.object(Ticket, "set_channel", new_callable=AsyncMock))
        self.delete = self.enterContext(patch.object(Ticket, "delete", new_callable=AsyncMock))
        self.enterContext(patch.object(ServerConfig, "add_ticket", new_callable=AsyncMock, return_value=Item()))
        self.collection = self.enterContext(patch.object(ServerConfig, "get_pymongo_collection"))
        self.collection.return_value.update_one = AsyncMock()
        self.enterContext(patch("src.cogs.main.tickets._ticket_channels", new_callable=AsyncMock, return_value=(self.category, self.mods)))
        self.enterContext(patch("src.cogs.main.tickets.moderator_target", new_callable=AsyncMock, return_value=self.mods))
        self.remember = self.enterContext(patch("src.cogs.main.tickets.remember_notification", new_callable=AsyncMock, return_value=True))

    async def test_creation_tracks_notice(self):
        await _open_ticket(self.guild, self.author, "Test", "Details")
        self.remember.assert_awaited_once_with(self.ticket.id, 1, 4, 5, initial=True)
        self.notice.delete.assert_not_awaited()
        self.channel.delete.assert_not_awaited()

    async def test_persistence_failure_rolls_back_notice_and_ticket(self):
        self.remember.return_value = False
        with self.assertRaises(PyMongoError):
            await _open_ticket(self.guild, self.author, "Test", "Details")
        self.notice.delete.assert_awaited_once()
        self.channel.delete.assert_awaited_once()
        self.delete.assert_awaited_once()
