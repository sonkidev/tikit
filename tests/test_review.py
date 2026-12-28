import unittest
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock, patch

import discord
from beanie import PydanticObjectId

from src.cogs.main.views import ModeratorNotification, ReviewButton
from src.database.models import ServerConfig, Ticket


class ReviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(
            patch(
                "src.cogs.main.views.moderation.moderator_target",
                new_callable=AsyncMock,
            )
        )
        self.oid = PydanticObjectId()
        self.channel = Mock(spec=discord.TextChannel, id=10)
        self.pin = self.channel.get_partial_message.return_value = AsyncMock()
        self.member = Mock(spec=discord.Member, id=2, display_name="Kai")
        self.click = Mock(
            guild=Mock(id=1),
            channel_id=20,
            user=self.member,
            message=AsyncMock(),
            response=AsyncMock(),
            edit_original_response=AsyncMock(),
        )
        self.click.guild.get_channel.return_value = self.channel
        self.config = Item(
            moderator_channel_id=20, moderators_list=[2, 3], tickets=[str(self.oid)]
        )
        self.enterContext(
            patch.object(
                ServerConfig,
                "find_one",
                new_callable=AsyncMock,
                return_value=self.config,
            )
        )
        fields = dict(
            id=self.oid,
            short_id="a1b2",
            assigned_channel_id=10,
            author_id=5,
            participant_ids=[],
            title="Title",
            description="Details",
        )
        self.review = Item(**fields, status="Reviewing", moderator_id=2)
        self.open = Item(**fields, status="Opened", moderator_id=None)
        self.find = self.enterContext(
            patch.object(
                Ticket, "find_one", new_callable=AsyncMock, return_value=self.review
            )
        )
        self.release = self.enterContext(
            patch.object(Ticket, "release_review", return_value=self.open)
        )
        self.claim = self.enterContext(
            patch.object(Ticket, "start_review", return_value=self.review)
        )

    def button(self, view):
        return next(
            item for item in view.walk_children() if isinstance(item, ReviewButton)
        )

    async def test_release_then_reassign(self):
        button = self.button(ModeratorNotification(self.review, 30))
        key = button.item.custom_id
        match = ReviewButton.__discord_ui_compiled_template__.fullmatch(key)
        restored = await ReviewButton.from_custom_id(self.click, button.item, match)
        await restored.callback(self.click)
        self.release.assert_awaited_once_with(self.oid, 2, actor_name="Kai")
        self.assertIsNone(self.channel.set_permissions.await_args.kwargs["overwrite"])
        self.assertIn(
            "Moderator: None",
            str(self.pin.edit.await_args.kwargs["view"].to_components()),
        )
        accept = self.button(self.click.message.edit.await_args.kwargs["view"])
        self.assertEqual(accept.item.custom_id, f"tikit:accept:{self.oid}:30")
        self.member.id = self.review.moderator_id = 3
        await accept.callback(self.click)
        self.claim.assert_awaited_once_with(1, self.oid, 3, actor_name="Kai")
        self.assertTrue(self.channel.set_permissions.await_args.kwargs["view_channel"])
        self.assertTrue(
            self.button(self.click.message.edit.await_args.kwargs["view"]).release
        )

    async def test_replacement_notice_is_tracked(self):
        self.channel.guild = self.click.guild
        replacement_channel = Mock(spec=discord.TextChannel, id=20)
        replacement = replacement_channel.send.return_value
        replacement.id = 21
        self.click.message.edit.side_effect = discord.HTTPException(
            Mock(status=500, reason="Error"), "failed"
        )
        with (
            patch("src.cogs.main.views.moderation.moderator_target", new_callable=AsyncMock, return_value=replacement_channel),
            patch("src.cogs.main.views.moderation.remember_notification", new_callable=AsyncMock, return_value=True) as remember,
            self.assertLogs("src.cogs.main.views.moderation"),
        ):
            await self.button(ModeratorNotification(self.open, 30)).callback(self.click)
        remember.assert_awaited_once_with(self.oid, 1, 20, 21)
        replacement.delete.assert_not_awaited()

    async def test_other_reviewer_denied(self):
        self.member.id = 3
        self.find.return_value = None
        await self.button(ModeratorNotification(self.review, 30)).callback(self.click)
        self.find.assert_awaited_once_with(
            {"guild_id": 1, "_id": self.oid, "status": "Reviewing", "moderator_id": 3}
        )
        self.release.assert_not_called()
        self.channel.set_permissions.assert_not_called()

    async def test_permission_failure_keeps_assignment(self):
        self.channel.set_permissions.side_effect = discord.Forbidden(
            Mock(status=403, reason="Forbidden"), "Denied"
        )
        with self.assertLogs("src.cogs.main.moderation"):
            await self.button(ModeratorNotification(self.review, 30)).callback(
                self.click
            )
        self.release.assert_not_called()
        self.click.message.edit.assert_not_called()

    async def test_author_keeps_access(self):
        self.review.author_id = 2
        await self.button(ModeratorNotification(self.review, 30)).callback(self.click)
        self.channel.set_permissions.assert_not_called()
        self.release.assert_awaited_once()

    async def test_closed_during_release(self):
        self.release.return_value = None
        await self.button(ModeratorNotification(self.review, 30)).callback(self.click)
        self.click.message.edit.assert_not_called()

    async def test_invited_reviewer_keeps_access(self):
        self.review.participant_ids = [2]
        await self.button(ModeratorNotification(self.review, 30)).callback(self.click)
        self.channel.set_permissions.assert_not_called()
        self.release.assert_awaited_once()
