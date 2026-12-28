from discord import File, ui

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


class TicketClosed(TicketNotice):
    def __init__(
        self,
        short_id: str,
        closed_by_id: int,
        transcript: File,
        *,
        dm_failed: bool = False,
    ) -> None:
        message = f"Ticket #{short_id} was closed by <@{closed_by_id}>."
        if dm_failed:
            message += "\nCould not send the transcript to the author by DM."
        super().__init__(message)
        self.add_item(ui.File(transcript))
