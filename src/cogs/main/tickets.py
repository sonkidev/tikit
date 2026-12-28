import logging
from contextlib import AsyncExitStack
from functools import partial

import discord
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.config.secrets import MAX_OPEN_TICKETS
from src.database.limits import TicketLimitReached
from src.database.models import ServerConfig, Ticket
from src.database.ticket_ids import NoTicketNumbersAvailable

from .moderation import review_lock
from .notifications import remember_notification
from .privacy import moderator_target
from .views import (
    ModeratorNotification,
    ServerNotConfigured,
    TicketCreated,
    TicketInfo,
    TicketModal,
    TicketNotice,
)

logger = logging.getLogger(__name__)


async def _ticket_channels(
    guild: discord.Guild,
) -> tuple[discord.CategoryChannel, discord.TextChannel] | None:
    config = await ServerConfig.find_one({"guild_id": guild.id})
    if (
        config is None
        or not config.tickets_category_id
        or not config.moderator_channel_id
        or not config.moderators_list
    ):
        return None

    category = guild.get_channel(config.tickets_category_id)
    moderator_channel = guild.get_channel(config.moderator_channel_id)
    if not isinstance(category, discord.CategoryChannel):
        return None
    if not isinstance(moderator_channel, discord.TextChannel):
        return None

    return category, moderator_channel


async def _open_ticket(
    guild: discord.Guild, author: discord.Member, title: str, description: str
) -> TicketNotice:
    # Setup may have changed while the author was filling out the form.
    channels = await _ticket_channels(guild)
    if channels is None:
        return ServerNotConfigured()
    category, moderator_channel = channels
    if await moderator_target(guild, moderator_channel.id) is None:
        return ServerNotConfigured()
    access = discord.PermissionOverwrite(
        view_channel=True, send_messages=True, read_message_history=True
    )
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        author: access,
        guild.me: access,
    }

    # Undo partial creation if Discord or MongoDB rejects a later step.
    # Release the review lock only after rollback has finished.
    async with AsyncExitStack() as gates, AsyncExitStack() as rollback:
        ticket = await Ticket.create_ticket(
            guild_id=guild.id,
            author_id=author.id,
            title=title,
            description=description,
            limit=MAX_OPEN_TICKETS,
        )
        rollback.push_async_callback(ticket.delete)
        await gates.enter_async_context(review_lock(ticket.id))
        channel = await guild.create_text_channel(
            f"ticket-{ticket.short_id}", category=category, overwrites=overwrites
        )
        rollback.push_async_callback(channel.delete)
        await ticket.set_channel(channel.id)
        info = await channel.send(
            view=TicketInfo(ticket), allowed_mentions=discord.AllowedMentions.none()
        )
        await info.pin(reason="Ticket details")
        if await ServerConfig.add_ticket(guild.id, str(ticket.id)) is None:
            return ServerNotConfigured()
        rollback.push_async_callback(
            ServerConfig.get_pymongo_collection().update_one,
            {"guild_id": guild.id},
            {"$pull": {"tickets": str(ticket.id)}},
        )
        target = await moderator_target(guild, moderator_channel.id)
        if target is None:
            return ServerNotConfigured()
        notification = await target.send(
            view=ModeratorNotification(ticket, info.id),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        rollback.push_async_callback(notification.delete)
        if not await remember_notification(
            ticket.id, guild.id, target.id, notification.id, initial=True
        ):
            raise PyMongoError("Could not persist moderator notification")
        rollback.pop_all()

    return TicketCreated(channel.id)


async def create_ticket(
    author_id: int, interaction: discord.Interaction, title: str, description: str
) -> None:
    await interaction.response.defer(ephemeral=True, thinking=True)
    guild = interaction.guild
    author = interaction.user
    if (
        guild is None
        or not isinstance(author, discord.Member)
        or author.id != author_id
    ):
        view = ServerNotConfigured()
    else:
        try:
            view = await _open_ticket(guild, author, title, description)
        except TicketLimitReached:
            view = TicketNotice(
                "You reached the active ticket limit for this server. Close a ticket first."
            )
        except NoTicketNumbersAvailable:
            view = TicketNotice(
                "All ticket numbers are in use. Please try again later."
            )
        except discord.Forbidden:
            logger.exception("Insufficient permissions in guild %s", guild.id)
            view = TicketNotice(
                "Tikit lacks the required permissions. Please contact a server admin."
            )
        except (discord.HTTPException, PyMongoError, ValidationError):
            logger.exception("Ticket creation failed in guild %s", guild.id)
            view = TicketNotice("Could not create your ticket. Please try again later.")

    await interaction.edit_original_response(view=view)


async def show_ticket_form(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    try:
        if guild is not None and await _ticket_channels(guild):
            await interaction.response.send_modal(
                TicketModal(partial(create_ticket, interaction.user.id))
            )
            return
        view = ServerNotConfigured()
    except (PyMongoError, ValidationError):
        logger.exception("Could not load ticket settings")
        view = TicketNotice("Could not load server settings. Please try again.")
    await interaction.response.send_message(view=view, ephemeral=True)
