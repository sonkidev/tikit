from unittest.mock import AsyncMock, patch

from src.cogs.main.closing import close_ticket
from src.database.models import Ticket
from tests.closing_fixture import ClosingFixture


class ClosingTests(ClosingFixture):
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
        self.freeze.assert_awaited_once_with(self.ticket, self.channel)
        self.restore.assert_not_awaited()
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
        self.restore.assert_awaited_once_with(self.ticket, self.channel)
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
        self.restore.assert_awaited_once_with(self.ticket, self.channel)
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
        self.restore.assert_awaited_once_with(self.ticket, self.channel)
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
        self.restore.assert_awaited_once_with(self.ticket, self.channel)
        self.finish.assert_awaited_once_with(self.ticket, 5, None)
        self.channel.delete.assert_not_called()

    async def test_missing_attachment_rolls_back(self):
        self.receipt.edit.return_value.attachments = []
        with self.assertLogs("src.cogs.main.delivery"):
            await close_ticket(self.interaction)
        self.restore.assert_awaited_once_with(self.ticket, self.channel)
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
