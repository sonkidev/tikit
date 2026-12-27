from typing import Annotated
from pydantic import Field

DiscordId = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
