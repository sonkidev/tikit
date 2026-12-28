from discord import ui

from ..constants import ACCENT_SIDEBAR_COLOR


class TicketNotice(ui.LayoutView):
    def __init__(self, message: str) -> None:
        super().__init__(timeout=None)
        self.add_item(
            ui.Container(ui.TextDisplay(message), accent_color=ACCENT_SIDEBAR_COLOR)
        )


class ServerNotConfigured(TicketNotice):
    def __init__(self) -> None:
        super().__init__(
            "The admins haven't set up Tikit for this server yet. Please try again later."
        )


class TicketCreated(TicketNotice):
    def __init__(self, channel_id: int) -> None:
        super().__init__(f"Your ticket was created in <#{channel_id}>.")
