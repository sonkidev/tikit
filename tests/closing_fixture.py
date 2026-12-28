import unittest
from io import BytesIO
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock, patch

import discord

from src.database.models import Ticket


class ClosingFixture(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = Mock(id=1)
        self.channel = Mock(spec=discord.TextChannel, id=2, guild=self.guild)
        self.mods = Mock(spec=discord.TextChannel, id=3, guild=self.guild)
        self.guild.get_channel.return_value = self.mods
        self.author = AsyncMock()
        self.guild.get_member.return_value = self.author
        self.interaction = Item(
            guild=self.guild,
            channel=self.channel,
            user=Item(id=5),
            response=AsyncMock(),
            client=AsyncMock(),
            edit_original_response=AsyncMock(),
            followup=AsyncMock(),
        )
        ticket = Ticket.model_construct(
            id="abc",
            short_id="1x23",
            guild_id=1,
            assigned_channel_id=2,
            author_id=4,
            status="Closing",
            moderator_id=5,
        )
        self.ticket = ticket
        collection = self.enterContext(patch.object(Ticket, "get_pymongo_collection"))
        collection.return_value.find_one = AsyncMock(return_value={"_id": ticket.id})
        self.notifications = self.enterContext(
            patch("src.cogs.main.closing.remove_notifications")
        )
        self.deleted = self.enterContext(
            patch("src.cogs.main.closing.confirm_deletion")
        )
        self.close = self.enterContext(
            patch("src.cogs.main.closing.begin_close", return_value=ticket)
        )
        self.changed = self.enterContext(
            patch("src.cogs.main.delivery.snapshot_changed", return_value=False)
        )
        self.freeze = self.enterContext(patch("src.cogs.main.delivery.freeze"))
        self.restore = self.enterContext(patch("src.cogs.main.delivery.restore"))
        self.claim_dm = self.enterContext(
            patch("src.cogs.main.delivery.claim_dm", return_value=True)
        )
        self.finish = self.enterContext(
            patch("src.cogs.main.delivery.finish_close", return_value=True)
        )
        self.target = self.enterContext(
            patch("src.cogs.main.delivery.moderator_target", return_value=self.mods)
        )
        self.reserve = self.enterContext(
            patch("src.cogs.main.delivery.reserve_archive", return_value=True)
        )
        self.receipt = self.mods.send.return_value
        self.receipt.id = self.receipt.edit.return_value.id = 123
        self.receipt.edit.return_value.attachments = [Item(filename="ticket.html")]
        self.receipt.edit.return_value.components = []
        self.export = self.enterContext(
            patch(
                "src.cogs.main.delivery.export_ticket",
                return_value=discord.File(BytesIO(b"archive"), filename="ticket.html"),
            )
        )
        self.forbidden = discord.Forbidden(
            Mock(status=403, reason="Forbidden"), "denied"
        )
