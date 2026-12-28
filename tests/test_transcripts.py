import unittest
from datetime import UTC, datetime
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, Mock
from zipfile import ZipFile

from src.cogs.main.views import TicketClosed
from src.transcripts import conversation, export_ticket, pack


class TranscriptTests(unittest.IsolatedAsyncioTestCase):
    async def test_versions_and_avatar(self):
        now = datetime.now(UTC)
        history = Mock()
        events = [
            Item(
                event=kind,
                data=data,
                occurred_at=now,
                discord_message_id=1,
                author_id=2,
                before=None,
            )
            for kind, data in [
                ("created", {"content": "First <script>alert(1)</script>"}),
                ("edited", {"content": "Second"}),
                (
                    "edited",
                    {
                        "attachments": [
                            {"filename": "test", "url": "javascript:alert(1)"}
                        ]
                    },
                ),
                ("deleted", None),
            ]
        ]
        history.find.return_value.to_list = AsyncMock(return_value=events)
        ticket = Item(
            short_id="a0b1",
            activities=[],
            created_at=now,
            closed_at=now,
            author_id=2,
            moderator_id=3,
            closed_by_id=2,
            assigned_channel_id=7,
            title="Issue & help",
            description="Details",
            message_history=lambda: history,
        )
        avatar = Mock()
        avatar.with_size.return_value.with_format.return_value.read = AsyncMock(
            return_value=b"PNG"
        )
        member = Item(
            display_avatar=avatar, display_name="Alex", bot=False, color=Item(value=0)
        )
        guild = Item(
            filesize_limit=1000000,
            name="Guild",
            get_member=lambda uid: member if uid == 2 else None,
            fetch_member=AsyncMock(side_effect=TimeoutError),
        )
        file = await export_ticket(ticket, guild)
        html = file.fp.read().decode()
        for expected in (
            "Issue &amp; help",
            "Details",
            "First &lt;script&gt;",
            "Second",
            "Deleted",
            "Alex",
            "User 3",
            "data:image/png;base64,UE5H",
            "Edit history",
        ):
            self.assertIn(expected, html)
        self.assertNotIn("<script>", html)
        self.assertNotIn("javascript:", html)
        self.assertIn(
            "attachment://" + file.filename,
            str(TicketClosed("a0b1", 2, file).to_components()),
        )

    def test_uncached_deletion(self):
        event = Item(
            event="deleted",
            data=None,
            occurred_at=datetime.now(UTC),
            discord_message_id=1,
            author_id=None,
            before=None,
        )
        self.assertEqual(conversation([event])[1].deleted, event.occurred_at)

    def test_zip(self):
        file = pack(b"a" * 10000, "chat.html", 500)
        with ZipFile(file.fp) as archive:
            self.assertEqual(archive.read("chat.html"), b"a" * 10000)
