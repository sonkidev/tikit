from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import discord
from beanie import PydanticObjectId

from src.cogs.main.closing import close_ticket
from src.cogs.main.freeze import freeze, restore
from src.database.models import Ticket
from tests.closing_fixture import ClosingFixture


class FreezeTests(ClosingFixture):
    async def test_freeze_failure_aborts_export(self):
        self.freeze.side_effect = self.forbidden
        with self.assertLogs("src.cogs.main.delivery"):
            await close_ticket(self.interaction)
        self.export.assert_not_called()
        self.finish.assert_awaited_once_with(self.ticket, 5, None)
        self.channel.delete.assert_not_called()

    async def test_dirty_snapshot_aborts_close(self):
        self.finish.side_effect = [False, True]
        self.changed.side_effect = [False, True]
        await close_ticket(self.interaction)
        edit = self.receipt.edit.return_value.edit
        self.assertEqual(edit.await_args.kwargs["attachments"], [])
        self.restore.assert_awaited_once()
        self.author.send.assert_not_called()
        self.channel.delete.assert_not_called()

    async def test_permissions_survive_retry_and_rollback(self):
        old = datetime.now(UTC) - timedelta(seconds=10)
        ticket = Ticket.model_construct(
            id=PydanticObjectId(),
            guild_id=1,
            author_id=4,
            status="Closing",
            closing_since=old,
            close_token=PydanticObjectId(),
        )
        everyone = self.guild.default_role = discord.Object(id=1)
        bot = self.guild.me = discord.Object(id=6)
        member, role = discord.Object(id=4), discord.Object(id=7)
        fresh = Mock(spec=discord.TextChannel, guild=self.guild, id=2)
        fresh.overwrites = {
            everyone: discord.PermissionOverwrite(view_channel=False),
            role: discord.PermissionOverwrite(send_messages_in_threads=True),
            member: discord.PermissionOverwrite(send_messages=True, view_channel=True),
            bot: discord.PermissionOverwrite(send_messages=True),
        }
        self.guild.fetch_channel = AsyncMock(return_value=fresh)
        collection = Ticket.get_pymongo_collection()
        collection.update_one = AsyncMock(return_value=Mock(matched_count=1))

        async def apply(overwrites, reason):
            self.assertTrue(ticket.send_backup)
            fresh.overwrites = overwrites

        fresh.edit.side_effect = apply
        await freeze(ticket, self.channel)
        self.assertGreater(ticket.closing_since, old)
        self.assertFalse(fresh.overwrites[member].send_messages)
        self.assertFalse(fresh.overwrites[role].send_messages_in_threads)
        self.assertFalse(fresh.overwrites[everyone].send_messages)
        self.assertTrue(fresh.overwrites[bot].send_messages)
        # Simulate a second attempt starting with the first attempt's backup.
        await freeze(ticket, self.channel)
        fresh.overwrites[member].add_reactions = False
        await restore(ticket, self.channel)
        self.assertTrue(fresh.overwrites[member].send_messages)
        self.assertFalse(fresh.overwrites[member].add_reactions)
        self.assertTrue(fresh.overwrites[role].send_messages_in_threads)
        self.assertIsNone(fresh.overwrites[everyone].send_messages)
        self.assertFalse(fresh.overwrites[everyone].view_channel)
