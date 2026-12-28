import unittest
from datetime import datetime
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock, patch

from beanie import PydanticObjectId

from src.cogs.main.export import send_export, ticket_choices
from src.database.models import Ticket
from src.transcripts.people import Person
from src.transcripts.render import render


class ExportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.interaction = Item(
            guild=Item(id=1, owner_id=9),
            user=Item(id=2),
            response=AsyncMock(),
            edit_original_response=AsyncMock(),
        )
        self.find = self.enterContext(patch.object(Ticket, "find"))
        self.results = AsyncMock(return_value=[])
        self.find.return_value.limit.return_value.to_list = self.results
        self.recheck = self.enterContext(
            patch.object(Ticket, "find_one", new_callable=AsyncMock)
        )
        self.export = self.enterContext(patch("src.cogs.main.export.export_ticket"))

        self.export.return_value = Mock()

    async def test_access_revoked_during_render(self):
        ticket = Item(id=PydanticObjectId())
        self.results.return_value = [ticket]
        self.recheck.return_value = None
        await send_export(self.interaction, "kp2c")
        self.export.assert_awaited_once()
        query = self.recheck.await_args.args[0]
        self.assertEqual(query["_id"], ticket.id)
        self.assertEqual(query["guild_id"], 1)
        self.assertEqual(query["$or"], [{"author_id": 2}, {"moderator_id": 2}])
        self.assertNotIn(
            "attachments", self.interaction.edit_original_response.await_args.kwargs
        )
        self.export.return_value.close.assert_called_once()

    async def test_reused_number_requires_selection(self):
        self.results.return_value = [object(), object()]
        await send_export(self.interaction, " #KP2C ")
        self.assertEqual(self.find.call_args.args[0]["short_id"], "kp2c")
        self.export.assert_not_awaited()
        self.interaction.edit_original_response.assert_awaited_once()

    async def test_suggestion_and_manual_selection_recheck_access(self):
        collection = self.enterContext(patch.object(Ticket, "get_pymongo_collection"))
        find = collection.return_value.find
        oid = PydanticObjectId()
        row = dict(
            _id=oid, short_id="kp2c", created_at=datetime.now(), title="Help.*" * 30
        )
        cursor = find.return_value.sort.return_value.limit.return_value
        cursor.to_list = AsyncMock(return_value=[row])
        (choice,) = await ticket_choices(self.interaction, "Help.*")
        self.assertIn("Help.*", choice.name)
        self.assertLessEqual(len(choice.name), 100)
        scope = [{"author_id": 2}, {"moderator_id": 2}]
        self.assertEqual(find.call_args.args[0]["$or"], scope)
        self.assertIn(
            r"Help\.\*",
            str(find.call_args.args[0]["$and"][0]["$or"][1]["title"]["$regex"]),
        )
        await send_export(self.interaction, choice.value)
        query = self.find.call_args.args[0]
        self.assertEqual(query["_id"], oid)
        self.assertEqual(query["guild_id"], 1)
        self.assertEqual(query["$or"], scope)
        self.export.assert_not_awaited()

    async def test_owner_download_is_private_and_guild_scoped(self):
        self.interaction.user.id = 9
        ticket = Item(id=PydanticObjectId())
        self.results.return_value = [ticket]
        await send_export(self.interaction, "kp2c")
        query = self.find.call_args.args[0]
        self.assertEqual(query["guild_id"], 1)
        self.assertNotIn("$or", query)
        self.interaction.response.defer.assert_awaited_once_with(
            ephemeral=True, thinking=True
        )
        self.export.assert_awaited_once_with(ticket, self.interaction.guild)
        self.interaction.edit_original_response.assert_awaited_once_with(
            attachments=[self.export.return_value]
        )

    def test_open_transcript(self):
        ticket = Item(
            short_id="kp2c",
            title="Help",
            description="Test",
            author_id=1,
            moderator_id=None,
            created_at=datetime.now(),
            closed_at=None,
            activities=[],
        )
        html = render(ticket, "Guild", {}, {1: Person("Author")}).decode()
        self.assertIn(">Open</span>", html)
        self.assertNotIn("Closed by", html)
