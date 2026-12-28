from collections.abc import Awaitable, Callable

import discord
from discord import ui

from src.database.models import Ticket
from src.database.models.ticket import DESCRIPTION_LIMIT, TITLE_LIMIT

from ..constants import ACCENT_SIDEBAR_COLOR
from .notices import TicketNotice


class TicketModal(ui.Modal, title="Create a ticket"):
    subject = ui.Label(
        text="Issue title",
        component=ui.TextInput(
            placeholder="Summarize the problem", max_length=TITLE_LIMIT, required=True
        ),
    )
    details = ui.Label(
        text="Description",
        component=ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="What happened? Include any details that could help us.",
            max_length=DESCRIPTION_LIMIT,
            required=True,
        ),
    )

    def __init__(
        self, submit: Callable[[discord.Interaction, str, str], Awaitable[None]]
    ) -> None:
        super().__init__(timeout=600)
        self.submit = submit

    async def on_submit(self, interaction: discord.Interaction) -> None:
        title = self.subject.component.value.strip()
        description = self.details.component.value.strip()
        if not title or not description:
            await interaction.response.send_message(
                view=TicketNotice(
                    "Please enter both an issue title and a description."
                ),
                ephemeral=True,
            )
            return
        await self.submit(interaction, title, description)


class TicketInfo(ui.LayoutView):
    def __init__(self, ticket: Ticket) -> None:
        super().__init__(timeout=None)
        moderator = f"<@{ticket.moderator_id}>" if ticket.moderator_id else "None"
        container = ui.Container(
            ui.TextDisplay(
                f"# Ticket #{ticket.short_id}\nOpened by <@{ticket.author_id}>"
            ),
            accent_color=ACCENT_SIDEBAR_COLOR,
        )
        if ticket.title:
            container.add_item(ui.Separator())
            container.add_item(
                ui.TextDisplay(f"## {discord.utils.escape_markdown(ticket.title)}")
            )
        if ticket.description:
            container.add_item(
                ui.TextDisplay(discord.utils.escape_markdown(ticket.description))
            )
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(f"> Moderator: {moderator}"))
        self.add_item(container)
