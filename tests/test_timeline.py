import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as Item

from src.database.models.activity import TicketAction
from src.transcripts.messages import Entry
from src.transcripts.people import Person
from src.transcripts.render import render


class TimelineTests(unittest.TestCase):
    def test_handoff_between_messages(self):
        at = datetime(2026, 12, 1, 23, 59, 57)
        ticket = Item(
            short_id="abcd",
            title="Question",
            description="Help",
            author_id=1,
            moderator_id=3,
            closed_by_id=1,
            created_at=at,
            closed_at=at + timedelta(minutes=1),
            activities=[
                TicketAction(
                    kind=kind,
                    actor_id=uid,
                    actor_name=name,
                    occurred_at=at + timedelta(seconds=seconds),
                )
                for seconds, kind, uid, name in [
                    (1, "accepted", 2, "A <B>"),
                    (3, "released", 2, "A <B>"),
                    (4, "accepted", 3, "Chris"),
                ]
            ],
        )
        first = Entry(1, 1, at, {"content": "First"}, deleted=ticket.closed_at)
        second = Entry(
            2,
            2,
            at.replace(tzinfo=UTC) + timedelta(seconds=2),
            {"content": "Second"},
            versions=[(ticket.closed_at, {"content": "Old"})],
        )
        third = Entry(3, 3, at + timedelta(seconds=5), {"content": "Third"})
        html = render(
            ticket,
            "Guild",
            {1: first, 2: second, 3: third},
            {1: Person("Author"), 3: Person("Chris")},
        ).decode()
        pos = 0
        for marker in [
            "First",
            "A &lt;B&gt;</b> accepted the ticket",
            "Second",
            "December 02, 2026",
            "released the ticket",
            "Chris</b> accepted the ticket",
            "Third",
            "3 messages",
        ]:
            pos = html.index(marker, pos) + len(marker)
        self.assertNotIn("<B>", html)
        for name in ("user-round-check", "user-round-minus", "lock-keyhole"):
            self.assertIn(f'<svg class="icon icon-{name}"', html)
        self.assertIn("Lucide Icons and Contributors", html)

    def test_actions_without_messages(self):
        now = datetime.now(UTC)
        ticket = Item(
            short_id="0001",
            title="Test",
            description="",
            author_id=1,
            moderator_id=None,
            closed_by_id=1,
            created_at=now,
            closed_at=now,
            activities=[TicketAction(kind="released", actor_id=8)],
        )
        html = render(ticket, "Guild", {}, {1: Person("Author")}).decode()
        self.assertIn("User 8</b> released the ticket", html)
        self.assertIn("0 messages", html)
