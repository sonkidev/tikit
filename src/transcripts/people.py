import asyncio
from base64 import b64encode
from dataclasses import dataclass

import discord
from aiohttp import ClientError

from src.database.models import Ticket

from .messages import Entry


@dataclass
class Person:
    name: str
    avatar: str = ""
    color: str = ""
    bot: bool = False


async def participants(
    guild: discord.Guild, ticket: Ticket, entries: dict[int, Entry]
) -> dict[int, Person]:
    names = {e.author: e.data.get("author_name") for e in entries.values() if e.author}
    for action in ticket.activities:
        if action.target_id and not names.get(action.target_id):
            names[action.target_id] = action.target_name
        if action.actor_name and not names.get(action.actor_id):
            names[action.actor_id] = action.actor_name
    for uid in (ticket.author_id, ticket.moderator_id, ticket.closed_by_id):
        if uid:
            names.setdefault(uid, None)
    people = {uid: Person(name or f"User {uid}") for uid, name in names.items()}
    limit = asyncio.Semaphore(5)

    async def load(uid: int) -> None:
        async with limit:
            try:
                async with asyncio.timeout(8):
                    member = guild.get_member(uid) or await guild.fetch_member(uid)
                    color = str(member.color) if member.color.value else ""
                    person = Person(member.display_name, color=color, bot=member.bot)
                    people[uid] = person
                    asset = member.display_avatar.with_size(128).with_format("png")
                    person.avatar = b64encode(await asset.read()).decode("ascii")
            except (
                discord.DiscordException,
                ClientError,
                TimeoutError,
                OSError,
                ValueError,
            ):
                # Deleted accounts and CDN failures must not prevent an export.
                return

    await asyncio.gather(*(load(uid) for uid in names))
    return people
