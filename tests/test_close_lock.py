import asyncio
import unittest
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, patch

from beanie import PydanticObjectId

from src.cogs.main.closing import request_close
from src.cogs.main.moderation import review_lock
from src.database.models import Ticket


class CloseLockTests(unittest.IsolatedAsyncioTestCase):
    async def test_close_waits_for_review_permissions(self):
        ticket_id = PydanticObjectId()
        channel = Item(id=3, guild=Item(id=1))
        looked_up = asyncio.Event()

        async def lookup(*args):
            looked_up.set()
            return {"_id": ticket_id}

        collection = self.enterContext(patch.object(Ticket, "get_pymongo_collection"))
        collection.return_value.find_one = lookup
        begin = self.enterContext(
            patch("src.cogs.main.closing.begin_close", new_callable=AsyncMock)
        )
        async with review_lock(ticket_id):
            close = asyncio.create_task(request_close(channel, 2))
            await asyncio.wait_for(looked_up.wait(), timeout=1)
            begin.assert_not_awaited()
        await asyncio.wait_for(close, timeout=1)
        begin.assert_awaited_once_with(ticket_id, 1, 3, 2)
