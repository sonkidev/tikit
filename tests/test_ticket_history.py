import unittest
from datetime import UTC, datetime
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, patch

from beanie import PydanticObjectId

from src.cogs.main.history import TicketHistory
from src.database.models import MessageEvent, Ticket


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.history = TicketHistory()
        self.ticket_id = PydanticObjectId()
        self.message = Item(
            guild=Item(id=1),
            channel=Item(id=2),
            id=3,
            author=Item(id=4),
            created_at=datetime.now(UTC),
            content="Original",
            reference=Item(message_id=5),
            pinned=False,
            type=Item(value=0),
            flags=Item(value=0),
            embeds=[],
            components=[],
            stickers=[],
            attachments=[
                Item(id=6, filename="test.txt", url="https://example.org/test", size=42)
            ],
        )
        self.payload = Item(guild_id=1, channel_id=2, message_id=3, cached_message=None)
        collection = self.enterContext(patch.object(Ticket, "get_pymongo_collection"))
        self.find = collection.return_value.find_one = AsyncMock(
            return_value={"_id": self.ticket_id}
        )
        self.enterContext(patch.object(MessageEvent, "get_pymongo_collection"))
        self.write = self.enterContext(
            patch.object(MessageEvent, "insert_many", new_callable=AsyncMock)
        )

    async def test_versions_and_uncached_delete(self):
        await self.history.on_message(self.message)
        self.payload.cached_message = self.message
        self.payload.data = {"content": "Edited"}
        await self.history.on_raw_message_edit(self.payload)
        self.payload.cached_message = None
        self.payload.data = {"attachments": []}
        await self.history.on_raw_message_edit(self.payload)
        await self.history.on_raw_message_delete(self.payload)
        events = [call.args[0][0] for call in self.write.await_args_list]
        self.assertEqual(
            [e.event for e in events], ["created", "edited", "edited", "deleted"]
        )
        self.assertTrue(
            all(
                e.ticket_id == self.ticket_id and e.discord_message_id == 3
                for e in events
            )
        )
        self.assertEqual(events[0].data["replied_to"], 5)
        self.assertEqual(events[0].data["attachments"][0]["filename"], "test.txt")
        self.assertEqual(events[1].before["content"], "Original")
        self.assertEqual(events[1].data["content"], "Edited")
        self.assertEqual(events[2].data, {"attachments": []})
        self.assertIsNone(events[3].before)

    async def test_bulk_delete(self):
        self.payload.message_ids = {3, 7}
        self.payload.cached_messages = [self.message]
        await self.history.on_raw_bulk_message_delete(self.payload)
        first, second = self.write.await_args.args[0]
        self.assertEqual(first.before["content"], "Original")
        self.assertEqual(second.discord_message_id, 7)
        self.assertIsNone(second.before)

    async def test_only_ticket_channels(self):
        self.find.return_value = None
        await self.history.on_message(self.message)
        self.find.assert_awaited_once_with(
            {"guild_id": 1, "assigned_channel_id": 2, "status": {"$ne": "Closed"}},
            {"_id": 1, "status": 1},
        )
        self.message.guild = None
        await self.history.on_message(self.message)
        self.find.assert_awaited_once()
        self.write.assert_not_awaited()
