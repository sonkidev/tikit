import unittest
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock, patch

import discord
from beanie import PydanticObjectId
from pymongo.errors import PyMongoError

from src.cogs.main.participants import change_participant
from src.database.models import Ticket
from src.database.models.activity import TicketAction
from src.transcripts.timeline import action_row


class ParticipantTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.channel = Mock(spec=discord.TextChannel, id=10, guild=Mock(id=1))
        self.previous = discord.PermissionOverwrite(manage_messages=False)
        self.channel.overwrites_for.return_value = self.previous
        self.actor = Mock(id=2, display_name="Alex")
        self.target = Mock(
            id=3, display_name="Kai <Test>", guild=self.channel.guild, bot=False
        )
        self.ticket = Item(
            id=PydanticObjectId(),
            status="Reviewing",
            author_id=4,
            moderator_id=2,
            participant_ids=[],
            short_id="abc1",
        )
        self.enterContext(
            patch.object(
                Ticket, "find_one", new_callable=AsyncMock, return_value=self.ticket
            )
        )
        self.db = self.enterContext(
            patch.object(Ticket, "get_pymongo_collection")
        ).return_value
        self.db.find_one = AsyncMock(return_value={"_id": self.ticket.id})
        self.db.update_one = AsyncMock(return_value=Item(matched_count=1))

    async def test_invite(self):
        await change_participant(self.channel, self.actor, self.target)
        overwrite = self.channel.set_permissions.await_args.kwargs["overwrite"]
        self.assertTrue(
            overwrite.view_channel
            and overwrite.send_messages
            and overwrite.read_message_history
        )
        self.assertIs(overwrite.manage_messages, False)
        scope, update = self.db.update_one.await_args.args
        self.assertEqual(
            (scope["moderator_id"], scope["guild_id"], scope["assigned_channel_id"]),
            (2, 1, 10),
        )
        self.assertEqual(update["$addToSet"], {"participant_ids": 3})
        self.assertNotIn("$set", update)
        event = TicketAction.model_validate(update["$push"]["activities"])
        self.assertEqual((event.actor_id, event.target_id), (2, 3))
        html = action_row(event, {})
        self.assertIn("Alex</b> added", html)
        self.assertIn("Kai &lt;Test&gt;</strong> to the ticket", html)
        self.assertIn("icon-user-round-plus", html)

    async def test_rejections(self):
        for field, value in [
            ("moderator_id", 5),
            ("status", "Closed"),
            ("status", "Opened"),
            ("participant_ids", [3]),
            ("author_id", 3),
        ]:
            with self.subTest(field=field), patch.object(self.ticket, field, value):
                await change_participant(self.channel, self.actor, self.target)
        for field, value in [("id", 2), ("bot", True), ("guild", Mock(id=6))]:
            with self.subTest(field=field), patch.object(self.target, field, value):
                await change_participant(self.channel, self.actor, self.target)
        self.db.find_one.return_value = None
        await change_participant(self.channel, self.actor, self.target)
        self.db.update_one.assert_not_called()
        self.channel.set_permissions.assert_not_called()

    async def test_failed_save_restores_permissions(self):
        self.db.update_one.side_effect = PyMongoError("unavailable")
        with self.assertRaises(PyMongoError):
            await change_participant(self.channel, self.actor, self.target)
        self.assertIs(
            self.channel.set_permissions.await_args.kwargs["overwrite"], self.previous
        )

    async def test_ticket_changed(self):
        self.db.update_one.return_value.matched_count = 0
        await change_participant(self.channel, self.actor, self.target)
        self.assertIs(
            self.channel.set_permissions.await_args.kwargs["overwrite"], self.previous
        )

    async def test_discord_refuses(self):
        self.channel.set_permissions.side_effect = discord.Forbidden(
            Mock(status=403, reason="Forbidden"), "Denied"
        )
        with self.assertRaises(discord.Forbidden):
            await change_participant(self.channel, self.actor, self.target)
        self.db.update_one.assert_not_called()

    async def remove(self):
        return await change_participant(
            self.channel, self.actor, self.target, remove=True
        )

    async def test_remove(self):
        self.ticket.participant_ids = [3]
        await self.remove()
        access = self.channel.set_permissions.await_args.kwargs["overwrite"]
        self.assertIs(access.view_channel, False)
        self.assertIs(access.manage_messages, False)
        scope, update = self.db.update_one.await_args.args
        self.assertEqual(scope["participant_ids"], 3)
        self.assertEqual(update["$pull"], {"participant_ids": 3})
        event = TicketAction.model_validate(update["$push"]["activities"])
        html = action_row(event, {})
        self.assertIn("Alex</b> removed", html)
        self.assertIn("Kai &lt;Test&gt;</strong> from the ticket", html)
        self.assertIn("icon-user-round-x", html)

    async def test_remove_rejections(self):
        await self.remove()
        self.ticket.participant_ids = [2, 3, 4]
        for uid in (2, 4):
            with patch.object(self.target, "id", uid):
                await self.remove()
        with patch.object(self.ticket, "moderator_id", 7):
            await self.remove()
        self.channel.set_permissions.assert_not_called()
        self.db.update_one.assert_not_called()

    async def test_remove_rollback(self):
        self.ticket.participant_ids = [3]
        self.previous.view_channel = True
        self.db.update_one.return_value.matched_count = 0
        await self.remove()
        self.assertIs(
            self.channel.set_permissions.await_args.kwargs["overwrite"], self.previous
        )
