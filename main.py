import asyncio
import logging

import discord

from src.core.bot import Bot
from src.core.logger import setup_logging
from src.config.secrets import BOT_TOKEN

logger = logging.getLogger(__name__)


async def main():
    setup_logging()
    logger.info("Starting bot.")
    intents = discord.Intents.all()
    bot = Bot(command_prefix="!?", cogs_directory="src/cogs", intents=intents)
    if BOT_TOKEN is not None:
        await bot.start(BOT_TOKEN)
    else:
        logger.error("BOT_TOKEN wasn't configured, exiting.")
        return


if __name__ == "__main__":
    asyncio.run(main())
