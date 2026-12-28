import unittest
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock, patch

import discord

from src.cogs.main.cog import Main
from src.cogs.main.remove import invited_members, remove_member
from src.database.models import Ticket


class RemoveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = Mock(id=1)
        self.interaction = Item(
            guild=self.guild, channel_id=10, user=Item(id=2), response=AsyncMock()
        )
        self.members = {
            uid: Item(id=uid, name=f"user{uid}", display_name=f"Name {uid}", bot=False)
            for uid in range(1, 50)
        }
        self.guild.get_member.side_effect = self.members.get
        self.find = AsyncMock(return_value={"author_id": 1, "participant_ids": [3, 4]})
        collection = self.enterContext(patch.object(Ticket, "get_pymongo_collection"))
        collection.return_value.find_one = self.find

    async def choices(self, query=""):
        return [c.value for c in await invited_members(self.interaction, query)]

    async def test_scope(self):
        self.assertEqual(await self.choices(), ["3", "4"])
        self.assertEqual(
            self.find.await_args.args[0],
            {
                "guild_id": 1,
                "assigned_channel_id": 10,
                "status": "Reviewing",
                "moderator_id": 2,
            },
        )
        self.find.return_value = None
        self.assertEqual(await self.choices(), [])

    async def test_search_and_limit(self):
        self.find.return_value["participant_ids"] = list(range(1, 51))
        self.members[3].bot = True
        self.members[49].display_name = "Алиса"
        self.assertEqual(await self.choices(), list(map(str, range(4, 29))))
        for query in ("@USER49", "алис", "49"):
            self.assertEqual(await self.choices(query), ["49"])

    async def test_choice_and_invalid_input(self):
        with patch("src.cogs.main.remove.update_participant") as update:
            await remove_member(self.interaction, "3")
            update.assert_awaited_once_with(
                self.interaction, self.members[3], remove=True
            )
            await remove_member(self.interaction, "not a choice")
            self.assertTrue(
                self.interaction.response.send_message.await_args.kwargs["ephemeral"]
            )
            self.assertEqual(update.await_count, 1)

    async def test_command_schema(self):
        cog = Main()
        self.assertTrue(cog.remove.parameters[0].autocomplete)
        self.assertEqual(
            cog.remove.parameters[0].type, discord.AppCommandOptionType.string
        )
        self.assertEqual(cog.add.parameters[0].type, discord.AppCommandOptionType.user)
