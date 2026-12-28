from datetime import UTC, datetime, timedelta

from beanie import PydanticObjectId
from beanie.odm.queries.update import UpdateResponse

from .models import Ticket

# Longer than the Discord upload timeout. A crashed worker cannot block retries forever.
LEASE = timedelta(minutes=5)


async def begin_close(
    ticket_id: PydanticObjectId, guild_id: int, channel_id: int, actor_id: int
) -> Ticket | None:
    now = datetime.now(UTC)
    return await Ticket.find_one(
        {
            "_id": ticket_id,
            "guild_id": guild_id,
            "assigned_channel_id": channel_id,
            "$or": [{"author_id": actor_id}, {"moderator_id": actor_id}],
            "$and": [
                {
                    "$or": [
                        {"status": {"$in": ["Opened", "Reviewing"]}},
                        {"status": "Closing", "closing_since": {"$lte": now - LEASE}},
                    ]
                }
            ],
        }
    ).update(
        {
            "$set": {
                "status": "Closing",
                "closing_since": now,
                "close_token": PydanticObjectId(),
            }
        },
        response_type=UpdateResponse.NEW_DOCUMENT,
    )


def attempt(ticket: Ticket) -> dict:
    if not ticket.close_token or not ticket.closing_since:
        raise ValueError("Missing close attempt")
    return {"_id": ticket.id, "status": "Closing", "close_token": ticket.close_token}


async def snapshot_changed(ticket: Ticket) -> bool:
    return (
        await Ticket.get_pymongo_collection().find_one(
            {**attempt(ticket), "snapshot_dirty": True}, {"_id": 1}
        )
        is not None
    )


async def reserve_archive(ticket: Ticket, channel_id: int, message_id: int) -> bool:
    result = await Ticket.get_pymongo_collection().update_one(
        attempt(ticket),
        {"$set": {"pending_channel_id": channel_id, "pending_archive_id": message_id}},
    )
    return bool(result.matched_count)


async def finish_close(ticket: Ticket, actor_id: int, archive_id: int | None) -> bool:
    """Only the worker owning the current attempt can commit or roll it back."""
    selector = attempt(ticket)
    unset = {
        "closing_since": "",
        "close_token": "",
        "send_backup": "",
        "snapshot_dirty": "",
    }
    if archive_id is None:
        fields = {"status": "Reviewing" if ticket.moderator_id else "Opened"}
    else:
        selector["snapshot_dirty"] = {"$ne": True}
        unset.update(pending_channel_id="", pending_archive_id="")
        fields = {
            "status": "Closed",
            "closed_at": ticket.closing_since,
            "closed_by_id": actor_id,
            "archive_message_id": archive_id,
            "dm_pending": True,
        }
    result = await Ticket.get_pymongo_collection().update_one(
        selector,
        {"$set": fields, "$unset": unset},
    )
    return bool(result.matched_count)


async def claim_dm(ticket: Ticket) -> bool:
    """Claim one best-effort attempt, including after a restart."""
    result = await Ticket.get_pymongo_collection().update_one(
        {
            "_id": ticket.id,
            "guild_id": ticket.guild_id,
            "status": "Closed",
            "dm_pending": True,
        },
        {"$set": {"dm_pending": False}},
    )
    return bool(result.matched_count)
