import logging
import re

import discord
from beanie import PydanticObjectId
from discord import ui
from pydantic import ValidationError
from pymongo.errors import PyMongoError
from src.database.models import Ticket

from ..constants import ACCENT_SIDEBAR_COLOR
from ..moderation import change_review, review_lock
from ..notifications import remember_notification
from ..privacy import moderator_target
from .notices import TicketNotice
from .tickets import TicketInfo


class ReviewButton(
    ui.DynamicItem[ui.Button],
    template=r"tikit:(?P<action>accept|release):(?P<ticket>[0-9a-f]{24}):(?P<info>[0-9]{1,20})",
):
    def __init__(
        self, ticket_id: PydanticObjectId, info_id: int, *, release: bool = False
    ) -> None:
        self.release = release
        action = "release" if release else "accept"
        self.ticket_id = ticket_id
        self.info_id = info_id
        super().__init__(
            ui.Button(
                label="Release ticket" if release else "Accept ticket",
                style=discord.ButtonStyle.secondary
                if release
                else discord.ButtonStyle.success,
                custom_id=f"tikit:{action}:{ticket_id}:{info_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: ui.Item, match: re.Match[str], /
    ):
        return cls(
            PydanticObjectId(match["ticket"]),
            int(match["info"]),
            release=match["action"] == "release",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with review_lock(self.ticket_id):
                message = await self.update_review(interaction)
        except (PyMongoError, ValidationError, discord.HTTPException):
            logging.getLogger(__name__).exception(
                "Failed to update ticket %s", self.ticket_id
            )
            message = "Could not confirm the update. Please try again or contact a server admin."
        await interaction.edit_original_response(view=TicketNotice(message))

    async def update_review(self, interaction: discord.Interaction) -> str:
        if not interaction.guild or not await moderator_target(
            interaction.guild, interaction.channel_id
        ):
            return "The moderator channel is unavailable or no longer private."
        result = await change_review(interaction, self.ticket_id, release=self.release)
        if isinstance(result, str):
            return result
        ticket, channel = result
        assert interaction.message is not None
        # Keep the review state even if Discord rejects a display update.
        notification = ModeratorNotification(ticket, self.info_id)
        for message, view in (
            (interaction.message, notification),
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
                if message is interaction.message:
                    target = await moderator_target(
                        channel.guild, interaction.channel_id
                    )
                    if target is None:
                        continue
                    replacement = await target.send(
                        view=notification,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                    try:
                        if not await remember_notification(
                            ticket.id, channel.guild.id, target.id, replacement.id
                        ):
                            await replacement.delete()
                    except PyMongoError:
                        # No untracked duplicate should survive a failed write.
                        await replacement.delete()
                        raise
        if self.release:
            return f"Ticket #{ticket.short_id} is available for review again."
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
        if ticket.moderator_id is not None:
            container.add_item(ui.TextDisplay(f"Accepted by <@{ticket.moderator_id}>"))
        if ticket.status in ("Opened", "Reviewing"):
            assert ticket.id is not None
            container.add_item(
                ui.ActionRow(
                    ReviewButton(
                        ticket.id, info_id, release=ticket.status == "Reviewing"
                    )
                )
            )
        self.add_item(container)
