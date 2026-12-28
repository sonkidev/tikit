from pymongo import IndexModel
from pymongo.asynchronous.collection import AsyncCollection

from .ticket_ids import ACTIVE_STATUSES

SLOT_KEY = {"guild_id": 1, "author_id": 1, "user_slot": 1}
SLOT_INDEX = IndexModel(
    list(SLOT_KEY.items()),
    unique=True,
    partialFilterExpression={
        "status": {"$in": ACTIVE_STATUSES},
        "user_slot": {"$type": "int"},
    },
)


class TicketLimitReached(Exception):
    pass


async def available_slot(
    collection: AsyncCollection, guild_id: int, author_id: int, limit: int
) -> int:
    # Also count older tickets created while limits were disabled.
    rows = (
        await collection.find(
            {
                "guild_id": guild_id,
                "author_id": author_id,
                "status": {"$in": ACTIVE_STATUSES},
            },
            {"user_slot": 1},
        )
        .limit(limit)
        .to_list()
    )
    if len(rows) >= limit:
        raise TicketLimitReached
    occupied = {row.get("user_slot") for row in rows}
    return next(slot for slot in range(limit) if slot not in occupied)
