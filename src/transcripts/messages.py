from dataclasses import dataclass, field
from datetime import datetime

from discord.utils import snowflake_time

from src.database.models import MessageEvent


@dataclass
class Entry:
    id: int
    author: int | None
    created: datetime
    data: dict = field(default_factory=dict)
    versions: list[tuple[datetime, dict]] = field(default_factory=list)
    deleted: datetime | None = None

    def apply(self, event: MessageEvent) -> None:
        self.author = self.author or event.author_id
        if not self.data and event.before:
            self.data = event.before
        if event.event == "deleted":
            self.deleted = event.occurred_at
            return
        patch = event.data or {}
        updated = self.data | patch
        if event.event == "edited" and updated != self.data:
            self.versions.append((event.occurred_at, self.data))
        self.data = updated


def conversation(events: list[MessageEvent]) -> dict[int, Entry]:
    entries = {}
    for event in events:
        key = event.discord_message_id
        if key not in entries:
            created = (
                event.occurred_at if event.event == "created" else snowflake_time(key)
            )
            entries[key] = Entry(key, event.author_id, created)
        entries[key].apply(event)
    return dict(sorted(entries.items()))
