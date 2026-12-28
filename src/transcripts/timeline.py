from datetime import UTC, datetime
from html import escape

from src.database.models.activity import TicketAction

from .icons import icon
from .messages import Entry
from .people import Person


def utc(value: datetime) -> datetime:
    # PyMongo defaults to naive UTC. Discord snowflake timestamps are aware.
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def timeline(entries: dict[int, Entry], activities: list[TicketAction]):
    rows = [(utc(entry.created), entry) for entry in entries.values()]
    rows.extend((utc(action.occurred_at), action) for action in activities)
    return sorted(rows, key=lambda row: row[0])


def action_row(action: TicketAction, people: dict[int, Person]) -> str:
    person = people.get(action.actor_id)
    name = action.actor_name or (person.name if person else f"User {action.actor_id}")
    if action.kind in ("added", "removed"):
        target = people.get(action.target_id)
        display = action.target_name or (
            target.name if target else f"User {action.target_id}"
        )
        member = f'<strong title="{action.target_id}">{escape(display)}</strong>'
        if action.kind == "removed":
            symbol, label = "user-round-x", f"removed {member} from the ticket"
        else:
            symbol, label = "user-round-plus", f"added {member} to the ticket"
    else:
        symbol, label = {
            "accepted": ("user-round-check", "accepted the ticket"),
            "released": ("user-round-minus", "released the ticket"),
        }[action.kind]
    return (
        f'<div class="activity {action.kind} u{action.actor_id}">'
        f'<span aria-hidden="true">{icon(symbol)}</span>'
        f'<b title="{action.actor_id}">{escape(name)}</b> {label}'
        f"<time>{utc(action.occurred_at):%H:%M:%S}</time></div>"
    )
