import logging
import re

import discord
from beanie import PydanticObjectId
from discord import ui
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.models import Ticket

from ..constants import ACCENT_SIDEBAR_COLOR
from ..moderation import accept_ticket
from .notices import TicketNotice
from .tickets import TicketInfo


class AcceptTicket(
    ui.DynamicItem[ui.Button],
    template=r"tikit:accept:(?P<ticket>[0-9a-f]{24}):(?P<info>[0-9]{1,20})",
):
    def __init__(self, ticket_id: PydanticObjectId, info_id: int) -> None:
        self.ticket_id = ticket_id
        self.info_id = info_id
        super().__init__(
            ui.Button(
                label="Accept ticket",
                style=discord.ButtonStyle.success,
                custom_id=f"tikit:accept:{ticket_id}:{info_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: ui.Item, match: re.Match[str], /
    ):
        return cls(PydanticObjectId(match["ticket"]), int(match["info"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            message = await self.accept(interaction)
        except (PyMongoError, ValidationError, discord.HTTPException):
            logging.getLogger(__name__).exception(
                "Failed to accept ticket %s", self.ticket_id
            )
            message = (
                "Could not confirm ticket acceptance. Please contact a server admin."
            )
        await interaction.edit_original_response(view=TicketNotice(message))

    async def accept(self, interaction: discord.Interaction) -> str:
        result = await accept_ticket(interaction, self.ticket_id)
        if isinstance(result, str):
            return result
        ticket, channel = result
        assert interaction.message is not None
        # A display update must never release a ticket after access was granted.
        for message, view in (
            (interaction.message, ModeratorNotification(ticket, self.info_id)),
            (
                channel.get_partial_message(self.info_id),
                TicketInfo(ticket),
            ),
        ):
            try:
                await message.edit(
                    view=view, allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException:
                logging.getLogger(__name__).exception(
                    "Cannot update ticket message %s", message.id
                )
        return f"You accepted ticket #{ticket.short_id}. Open {channel.mention}."


class ModeratorNotification(ui.LayoutView):
    def __init__(self, ticket: Ticket, info_id: int) -> None:
        super().__init__(timeout=None)
        container = ui.Container(
            ui.TextDisplay(
                f"## Ticket #{ticket.short_id}\nOpened by <@{ticket.author_id}>"
            ),
            accent_color=ACCENT_SIDEBAR_COLOR,
        )
        if ticket.moderator_id is None:
            assert ticket.id is not None
            container.add_item(ui.ActionRow(AcceptTicket(ticket.id, info_id)))
        else:
            container.add_item(ui.TextDisplay(f"Accepted by <@{ticket.moderator_id}>"))
        self.add_item(container)
