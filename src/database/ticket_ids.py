from random import choices
from string import ascii_lowercase, digits

from pymongo import IndexModel
from pymongo.asynchronous.collection import AsyncCollection

ALPHABET = digits + ascii_lowercase
ID_LENGTH = 4
ACTIVE_STATUSES = ["Opened", "Reviewing", "Closing"]


SHORT_ID_KEY = {"guild_id": 1, "short_id": 1}
SHORT_ID_INDEX = IndexModel(
    list(SHORT_ID_KEY.items()),
    name="active_ticket_number_v2",
    unique=True,
    partialFilterExpression={
        "status": {"$in": ACTIVE_STATUSES},
        "short_id": {"$type": "string"},
    },
)


class NoTicketNumbersAvailable(Exception):
    pass


def random_short_id() -> str:
    return "".join(choices(ALPHABET, k=ID_LENGTH))


async def first_available_id(collection: AsyncCollection, guild_id: int) -> str:
    """Find a gap in a crowded guild without materializing the entire ID space."""
    query = {"guild_id": guild_id, "status": {"$in": ACTIVE_STATUSES}}
    cursor = collection.find(query, {"_id": 0, "short_id": 1}).sort("short_id", 1)
    candidate = 0
    async with cursor:
        async for ticket in cursor:
            if int(ticket["short_id"], 36) != candidate:
                break
            candidate += 1

    if candidate == len(ALPHABET) ** ID_LENGTH:
        raise NoTicketNumbersAvailable

    result = ""
    for _ in range(ID_LENGTH):
        candidate, digit = divmod(candidate, len(ALPHABET))
        result = ALPHABET[digit] + result
    return result
