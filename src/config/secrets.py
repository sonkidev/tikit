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
