import unittest
from io import BytesIO
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock, patch

import discord

from src.cogs.main.closing import close_ticket
from src.database.models import ServerConfig, Ticket


class ClosingTests(unittest.IsolatedAsyncioTestCase):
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
        ticket = Item(
            id="abc",
            short_id="1x23",
            guild_id=1,
            assigned_channel_id=2,
            author_id=4,
            closed_by_id=5,
        )
        self.close = self.enterContext(
            patch.object(Ticket, "close_ticket", return_value=ticket)
        )
        self.enterContext(
            patch.object(
                ServerConfig,
                "find_one",
                new_callable=AsyncMock,
                return_value=Item(moderator_channel_id=3),
            )
        )
        self.export = self.enterContext(
            patch(
                "src.cogs.main.delivery.export_ticket",
                return_value=discord.File(BytesIO(b"archive"), filename="ticket.html"),
            )
        )
        self.forbidden = discord.Forbidden(
            Mock(status=403, reason="Forbidden"), "denied"
        )

    async def test_two_independent_uploads_then_delete(self):
        order = []

        async def receive(destination, file, view, **_):
            self.assertEqual(file.fp.read(), b"archive")
            self.assertIn("attachment://ticket.html", str(view.to_components()))
            file.close()
            order.append(destination)

        async def dm(**kwargs):
            await receive("dm", **kwargs)

        async def archive(**kwargs):
            await receive("moderators", **kwargs)

        self.author.send.side_effect = dm
        self.mods.send.side_effect = archive
        self.channel.delete.side_effect = lambda **_: order.append("deleted")
        await close_ticket(self.interaction)
        self.guild.get_member.assert_called_once_with(4)
        self.guild.get_channel.assert_called_once_with(3)
        self.export.assert_awaited_once()
        self.assertEqual(order, ["dm", "moderators", "deleted"])
        self.channel.send.assert_not_called()

    async def test_closed_dms(self):
        self.author.send.side_effect = self.forbidden
        with self.assertLogs("src.cogs.main.delivery"):
            await close_ticket(self.interaction)
        view = self.mods.send.await_args.kwargs["view"]
        self.assertIn("Could not send", str(view.to_components()))
        self.channel.delete.assert_awaited_once()

    async def test_missing_member(self):
        self.guild.get_member.return_value = None
        await close_ticket(self.interaction)
        self.interaction.client.fetch_user.assert_awaited_once_with(4)
        self.interaction.client.fetch_user.return_value.send.assert_awaited_once()

    async def test_moderator_delivery_failed(self):
        self.mods.send.side_effect = self.forbidden
        with self.assertLogs("src.cogs.main.delivery"):
            await close_ticket(self.interaction)
        self.author.send.assert_awaited_once()
        self.channel.delete.assert_not_called()

    async def test_invalid_target(self):
        self.guild.get_channel.return_value = self.channel
        await close_ticket(self.interaction)
        self.channel.send.assert_not_called()
        self.channel.delete.assert_not_called()

    async def test_export_failed(self):
        self.export.side_effect = ValueError("Too large")
        with self.assertLogs("src.cogs.main.closing"):
            await close_ticket(self.interaction)
        self.channel.delete.assert_not_called()

    async def test_deletion_denied(self):
        self.channel.delete.side_effect = self.forbidden
        with self.assertLogs("src.cogs.main.closing"):
            await close_ticket(self.interaction)
        self.interaction.followup.send.assert_awaited_once()

    async def test_cannot_close(self):
        self.close.return_value = None
        with patch.object(
            Ticket, "find_one", new_callable=AsyncMock, return_value=None
        ):
            await close_ticket(self.interaction)
        self.export.assert_not_called()
        self.channel.delete.assert_not_called()
