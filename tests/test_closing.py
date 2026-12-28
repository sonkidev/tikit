import unittest
from io import BytesIO
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock, patch

import discord

from src.cogs.main.closing import close_ticket
from src.database.models import Ticket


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
        self.deleted = self.enterContext(
            patch("src.cogs.main.closing.confirm_deletion")
        )
        self.close = self.enterContext(
            patch("src.cogs.main.closing.begin_close", return_value=ticket)
        )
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

        async def archive(attachments, **kwargs):
            await receive("moderators", file=attachments[0], **kwargs)
            return self.receipt.edit.return_value

        self.author.send.side_effect = dm
        self.receipt.edit.side_effect = archive
        self.channel.delete.side_effect = lambda **_: order.append("deleted")
        await close_ticket(self.interaction)
        self.guild.get_member.assert_called_once_with(4)
        self.finish.assert_awaited_once_with(self.ticket, 5, 123)
        self.export.assert_awaited_once()
        self.deleted.assert_awaited_once_with(self.channel)
        self.assertEqual(order, ["moderators", "dm", "deleted"])
        self.channel.send.assert_not_called()

    async def test_closed_dms(self):
        self.author.send.side_effect = self.forbidden
        with self.assertLogs("src.cogs.main.delivery"):
            await close_ticket(self.interaction)
        view = self.interaction.edit_original_response.await_args.kwargs["view"]
        self.assertIn("unavailable", str(view.to_components()))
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
        self.author.send.assert_not_called()
        self.finish.assert_awaited_once_with(self.ticket, 5, None)
        self.channel.delete.assert_not_called()

    async def test_invalid_target(self):
        self.target.return_value = self.channel
        await close_ticket(self.interaction)
        self.channel.send.assert_not_called()
        self.channel.delete.assert_not_called()

    async def test_export_failed(self):
        self.export.side_effect = ValueError("Too large")
        with self.assertLogs("src.cogs.main.delivery"):
            await close_ticket(self.interaction)
        self.finish.assert_awaited_once_with(self.ticket, 5, None)
        self.channel.delete.assert_not_called()

    async def test_deletion_denied(self):
        self.channel.delete.side_effect = self.forbidden
        with self.assertLogs("src.cogs.main.closing"):
            await close_ticket(self.interaction)
        self.interaction.followup.send.assert_awaited_once()
        self.deleted.assert_not_awaited()

    async def test_cannot_close(self):
        self.close.return_value = None
        with patch.object(
            Ticket, "find_one", new_callable=AsyncMock, return_value=None
        ):
            await close_ticket(self.interaction)
        self.export.assert_not_called()
        self.channel.delete.assert_not_called()

    async def test_public_target_keeps_ticket(self):
        self.target.return_value = None
        await close_ticket(self.interaction)
        self.mods.send.assert_not_called()
        self.author.send.assert_not_called()
        self.channel.delete.assert_not_called()
        self.finish.assert_awaited_once_with(self.ticket, 5, None)

    async def test_delete_retry_skips_delivery(self):
        self.close.return_value = None
        self.ticket.status = "Closed"
        self.ticket.archive_message_id = 123
        with patch.object(
            Ticket, "find_one", new_callable=AsyncMock, return_value=self.ticket
        ):
            await close_ticket(self.interaction)
        self.channel.delete.assert_awaited_once()
        self.export.assert_not_called()

    async def test_retry_reuses_pending_message(self):
        self.ticket.pending_archive_id = 123
        self.ticket.pending_channel_id = self.mods.id
        self.mods.fetch_message.return_value = self.receipt
        await close_ticket(self.interaction)
        self.mods.send.assert_not_called()
        self.receipt.edit.assert_awaited_once()
        self.finish.assert_awaited_once_with(self.ticket, 5, 123)

    async def test_privacy_changed_before_upload(self):
        self.target.side_effect = [self.mods, None]
        await close_ticket(self.interaction)
        self.reserve.assert_awaited_once()
        self.receipt.edit.assert_not_called()
        self.finish.assert_awaited_once_with(self.ticket, 5, None)
        self.channel.delete.assert_not_called()

    async def test_missing_attachment_rolls_back(self):
        self.receipt.edit.return_value.attachments = []
        with self.assertLogs("src.cogs.main.delivery"):
            await close_ticket(self.interaction)
        self.finish.assert_awaited_once_with(self.ticket, 5, None)
        self.author.send.assert_not_called()
        self.channel.delete.assert_not_called()

    async def test_resume_after_archive_before_dm(self):
        self.close.return_value = None
        self.ticket.status = "Closed"
        self.ticket.closed_by_id = 4
        self.ticket.archive_message_id = 123
        self.ticket.dm_pending = True
        with patch.object(
            Ticket, "find_one", new_callable=AsyncMock, return_value=self.ticket
        ):
            await close_ticket(self.interaction)
        self.mods.send.assert_not_called()
        self.author.send.assert_awaited_once()
        self.channel.delete.assert_awaited_once()
