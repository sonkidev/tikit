import unittest
from datetime import UTC, datetime
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock, patch

import discord
from beanie import PydanticObjectId

from src.cogs.main.notifications import (
    belongs_to_ticket,
    remember_notification,
    remove_notifications,
)
from src.cogs.main.views import ModeratorNotification
from src.database.models import ServerConfig, Ticket
from src.database.models.ticket import NotificationRef


class NotificationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ticket = Ticket.model_construct(
            id=PydanticObjectId(),
            guild_id=1,
            short_id="t123",
            author_id=2,
            status="Closed",
            created_at=datetime.now(UTC),
            notifications_tracked=True,
            moderation_notifications=[NotificationRef(channel_id=3, message_id=4)],
        )
        self.guild = Mock(id=1, me=Item(id=5), fetch_channel=AsyncMock())
        self.channel = Mock(spec=discord.TextChannel, guild=self.guild, id=3)
        self.guild.fetch_channel.return_value = self.channel
        self.notice = self.message(4)
        self.channel.fetch_message.return_value = self.notice

    def message(self, message_id, *, ticket=None, author=5):
        ticket = ticket or self.ticket
        open_ticket = ticket.model_copy(update={"status": "Opened"})
        components = [
            discord.components._component_factory(payload, None)
            for payload in ModeratorNotification(open_ticket, 6).to_components()
        ]
        return Item(
            id=message_id, author=Item(id=author), components=components, delete=AsyncMock()
        )

    async def test_persists_exact_channel_and_message(self):
        collection = Mock(update_one=AsyncMock(return_value=Item(matched_count=1)))
        with patch.object(Ticket, "get_pymongo_collection", return_value=collection):
            self.assertTrue(await remember_notification(self.ticket.id, 1, 3, 4, initial=True))
        query, update = collection.update_one.await_args.args
        self.assertEqual(query["_id"], self.ticket.id)
        self.assertEqual(query["guild_id"], 1)
        self.assertEqual(query["status"], {"$in": ["Opened", "Reviewing"]})
        self.assertEqual(update["$addToSet"]["moderation_notifications"], {"channel_id": 3, "message_id": 4})
        self.assertEqual(update["$set"], {"notifications_tracked": True})

    async def test_deletes_tracked_notice_without_scanning(self):
        await remove_notifications(self.ticket, self.guild)
        self.guild.fetch_channel.assert_awaited_once_with(3)
        self.channel.fetch_message.assert_awaited_once_with(4)
        self.notice.delete.assert_awaited_once()
        self.channel.history.assert_not_called()

    async def test_never_deletes_unrelated_or_archive_message(self):
        other = self.ticket.model_copy(update={"id": PydanticObjectId()})
        unrelated = self.message(4, ticket=other)
        self.assertFalse(belongs_to_ticket(unrelated, self.ticket, 5))
        forged = self.message(4, author=99)
        self.assertFalse(belongs_to_ticket(forged, self.ticket, 5))
        archival = Item(id=4, author=Item(id=5), components=[], delete=AsyncMock())
        for message in (unrelated, forged, archival):
            self.channel.fetch_message.return_value = message
            await remove_notifications(self.ticket, self.guild)
            message.delete.assert_not_awaited()

    async def test_legacy_lookup_matches_exact_button_and_author(self):
        self.ticket.notifications_tracked = False
        self.ticket.moderation_notifications = []
        other = self.message(7, ticket=self.ticket.model_copy(update={"id": PydanticObjectId()}))
        forged = self.message(8, author=99)
        async def history(**_):
            for message in (other, forged, self.notice):
                yield message
        self.channel.history.side_effect = history
        with patch.object(ServerConfig, "find_one", new_callable=AsyncMock, return_value=Item(moderator_channel_id=3)):
            await remove_notifications(self.ticket, self.guild)
        self.notice.delete.assert_awaited_once()
        other.delete.assert_not_awaited()
        forged.delete.assert_not_awaited()
        self.assertEqual(self.channel.history.call_args.kwargs["limit"], 200)

    async def test_cross_guild_channel_is_not_touched(self):
        self.channel.guild = Item(id=99)
        await remove_notifications(self.ticket, self.guild)
        self.channel.fetch_message.assert_not_awaited()

    async def test_delete_failure_does_not_stop_other_notices(self):
        self.ticket.moderation_notifications.append(NotificationRef(channel_id=3, message_id=9))
        self.notice.delete.side_effect = discord.Forbidden(Mock(status=403, reason="Forbidden"), "denied")
        second = self.message(9)
        self.channel.fetch_message.side_effect = [self.notice, second]
        with self.assertLogs("src.cogs.main.notifications"):
            await remove_notifications(self.ticket, self.guild)
        second.delete.assert_awaited_once()
