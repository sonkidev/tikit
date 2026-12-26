import logging
import os

from discord.ext import commands
import discord
from src.database import connection


logger = logging.getLogger(__name__)


class Bot(commands.Bot):
    def __init__(
        self, command_prefix: str, intents: discord.Intents, cogs_directory: str
    ) -> None:
        super().__init__(
            command_prefix=command_prefix, intents=intents, help_command=None
        )
        self.cogs_directory = cogs_directory

    async def load_extensions(self):
        if not os.path.exists(self.cogs_directory):
            logger.error(f"Directory {self.cogs_directory} not found.")
            return

        for root, dirs, files in os.walk(self.cogs_directory):
            if "__init__.py" in files:
                rel_path = os.path.relpath(root, ".")
                ext_name = rel_path.replace(os.path.sep, ".")

                try:
                    await self.load_extension(ext_name)
                    logger.info(f"Extension {ext_name} was loaded successfully")
                except Exception as e:
                    logger.error(
                        f"Failed to load extension {ext_name}: {e}", exc_info=True
                    )

                dirs.clear()
                continue

            for file in files:
                if file.endswith(".py") and not file.startswith("_"):
                    file_path = os.path.join(root, file)
                    ext_name = os.path.splitext(file_path)[0].replace(os.path.sep, ".")

                    try:
                        await self.load_extension(ext_name)
                        logger.info(f"Extension {ext_name} was loaded successfully")
                    except Exception as e:
                        logger.error(
                            f"Failed to load extension {ext_name}: {e}", exc_info=True
                        )

    async def setup_hook(self) -> None:
        await connection.init()

        logger.info("Loading extensions...")
        await self.load_extensions()
        logger.info("Extensions loaded.")

        logger.info("Synchronising commands...")
        await self.tree.sync()
        logger.info("Commands synced.")

    async def on_ready(self) -> None:
        logger.info(
            f"Successfully started as {self.user.name if self.user else 'bot'} (ID: {self.user.id if self.user else 'unknown'})"
        )
