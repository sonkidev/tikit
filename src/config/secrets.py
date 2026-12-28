import os

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")

# MongoDB variables
MONGODB_URI: str | None = os.getenv("MONGODB_URI") or None
MONGODB_HOST: str = os.getenv("MONGODB_HOST", "localhost")
MONGODB_PORT: int = int(os.getenv("MONGODB_PORT", 27017))
MONGODB_PASS: str = os.getenv("MONGODB_PASS", "")
MONGODB_USERNAME: str = os.getenv("MONGODB_USERNAME", "")


def _limit(key: str, maximum: int) -> int:
    value = int(os.getenv(key, "0"))
    if not 0 <= value <= maximum:
        raise ValueError(f"{key} must be between 0 and {maximum}")
    return value


MAX_OPEN_TICKETS = _limit("MAX_OPEN_TICKETS", 1000000)
HISTORY_RETENTION_DAYS = _limit("HISTORY_RETENTION_DAYS", 365000)
