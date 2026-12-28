from discord import ui
import discord

ACCENT_SIDEBAR_COLOR = 9807270


class TicketInfo(ui.LayoutView):
    def __init__(self, author_id: int, moderator_id: int | None = None) -> None:
        super().__init__(timeout=None)

        self.add_item(
            ui.Container(
                ui.TextDisplay(
                    f"# <@{author_id}>'s ticket\n",
                ),
                ui.Separator(
                    visible=True,
                    spacing=discord.SeparatorSpacing.large,
                ),
                ui.TextDisplay(
                    f"> Moderator: {f'<@{moderator_id}>' if moderator_id else 'None'}",
                ),
                accent_color=ACCENT_SIDEBAR_COLOR,
            )
        )


class TicketNotice(ui.LayoutView):
    def __init__(self, message: str) -> None:
        super().__init__(timeout=None)
        self.add_item(
            ui.Container(ui.TextDisplay(message), accent_color=ACCENT_SIDEBAR_COLOR)
        )


class ServerNotConfigured(TicketNotice):
    def __init__(self) -> None:
        super().__init__("The admins haven't set up Tikit for this server yet. Please try again later.")


class TicketCreated(TicketNotice):
    def __init__(self, channel_id: int) -> None:
        super().__init__(f"Your ticket was created in <#{channel_id}>.")
