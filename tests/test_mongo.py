import asyncio
import os
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as Item
from uuid import uuid4

from beanie import init_beanie
from pymongo import AsyncMongoClient, IndexModel
from pymongo.errors import DuplicateKeyError

from src.cogs.main.history import TicketHistory
from src.cogs.main.retention import confirm_deletion, purge_history
from src.database.closure import begin_close, claim_dm, finish_close, reserve_archive
from src.database.limits import TicketLimitReached
from src.database.models import MessageEvent, ServerConfig, Ticket, __all_models__
from src.database.ticket_ids import SHORT_ID_KEY


@unittest.skipUnless(
    os.getenv("TIKIT_TEST_MONGODB_URI"), "Requires a disposable MongoDB"
)
class MongoTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = AsyncMongoClient(
            os.environ["TIKIT_TEST_MONGODB_URI"], serverSelectionTimeoutMS=5000
        )
        db = client["tikit_test_" + uuid4().hex]
        self.addAsyncCleanup(client.close)
        self.addAsyncCleanup(client.drop_database, db.name)
        # Simulate upgrading a database with the previous partial index.
        await db.Ticket.create_indexes(
            [
                IndexModel(
                    list(SHORT_ID_KEY.items()),
                    unique=True,
                    partialFilterExpression={
                        "status": {"$in": ["Opened", "Reviewing"]},
                        "short_id": {"$type": "string"},
                    },
                )
            ]
        )
        await init_beanie(database=db, document_models=__all_models__)
        self.collection = db.Ticket

    async def test_concurrent_limit_and_reuse(self):
        async def create(guild=1, author=2):
            return await Ticket.create_ticket(
                guild, author, "Help", "Description", limit=2
            )

        await Ticket.create_ticket(1, 2, "Legacy", "No slot")
        results = await asyncio.gather(
            *(create() for _ in range(8)), return_exceptions=True
        )
        self.assertEqual(sum(isinstance(r, TicketLimitReached) for r in results), 7)
        (ticket,) = [r for r in results if isinstance(r, Ticket)]
        await create(guild=3)
        await create(author=3)
        await ticket.set_channel(4)
        claim = await begin_close(ticket.id, 1, 4, 2)
        with self.assertRaises(TicketLimitReached):
            await create()
        await finish_close(claim, 2, 5)
        await create()

    async def test_concurrent_close_retry_and_recovery(self):
        ticket = await Ticket.create_ticket(1, 2, "Help", "Question")
        await ticket.set_channel(3)
        await Ticket.start_review(1, ticket.id, 4)

        async def close(actor):
            return await begin_close(ticket.id, 1, 3, actor)

        self.assertIsNone(await close(9))
        attempts = await asyncio.gather(close(2), close(4))
        (claim,) = [a for a in attempts if a]
        self.assertIsNone(claim.closed_at)
        self.assertIsNone(await Ticket.release_review(ticket.id, 4))
        with self.assertRaises(DuplicateKeyError):
            await Ticket(guild_id=1, author_id=7, short_id=ticket.short_id).insert()
        self.assertTrue(await reserve_archive(claim, 8, 7))
        await TicketHistory().record(
            1,
            3,
            [
                {
                    "event": "created",
                    "discord_message_id": 45,
                    "occurred_at": datetime.now(UTC),
                }
            ],
        )
        self.assertFalse(await finish_close(claim, 4, 7))
        self.assertTrue(await finish_close(claim, 4, None))
        self.assertEqual((await Ticket.get(ticket.id)).status, "Reviewing")
        stale = await close(4)
        past = datetime.now(UTC) - timedelta(minutes=6)
        await self.collection.update_one(
            {"_id": ticket.id}, {"$set": {"closing_since": past}}
        )
        retry = await close(2)
        self.assertEqual(retry.pending_archive_id, 7)
        self.assertFalse(await reserve_archive(stale, 8, 55))
        self.assertFalse(await finish_close(stale, 4, 6))
        self.assertTrue(await finish_close(retry, 2, 7))
        closed = await Ticket.get(ticket.id)
        self.assertIsNone(closed.pending_archive_id)
        self.assertTrue(closed.dm_pending)
        self.assertEqual(
            sum(await asyncio.gather(claim_dm(closed), claim_dm(closed))), 1
        )
        self.assertFalse((await Ticket.get(ticket.id)).dm_pending)
        self.assertEqual(
            (closed.status, closed.closed_by_id, closed.archive_message_id),
            ("Closed", 2, 7),
        )
        self.assertIsNone(await close(2))
        await Ticket(guild_id=1, author_id=7, short_id=ticket.short_id).insert()

    async def test_retention(self):
        old = datetime.now(UTC) - timedelta(days=31)
        ticket = await Ticket(
            guild_id=1,
            author_id=2,
            status="Closed",
            closed_at=old,
            archive_message_id=4,
            assigned_channel_id=3,
        ).insert()
        await ServerConfig(guild_id=1, tickets=[str(ticket.id)]).insert()
        await MessageEvent(
            ticket_id=ticket.id,
            guild_id=1,
            channel_id=3,
            discord_message_id=4,
            event="created",
            occurred_at=old,
        ).insert()
        await Ticket(guild_id=1, author_id=2, created_at=old).insert()
        await Ticket(
            guild_id=1,
            author_id=2,
            status="Closed",
            closed_at=datetime.now(UTC),
            archive_message_id=5,
        ).insert()
        await purge_history(0)
        self.assertEqual(await Ticket.count(), 3)
        await purge_history(30)
        self.assertEqual(await Ticket.count(), 3)
        self.assertEqual(await MessageEvent.count(), 1)
        await confirm_deletion(Item(guild=Item(id=1), id=3))
        await purge_history(30)
        self.assertEqual(await Ticket.count(), 2)
        self.assertIsNone(await Ticket.get(ticket.id))
        self.assertEqual(await MessageEvent.count(), 0)
        self.assertEqual((await ServerConfig.find_one({"guild_id": 1})).tickets, [])
