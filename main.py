"""Run LifeOS: python main.py"""

import logging
import sys

from lifeos.bot import LifeOSBot
from lifeos.brain import Brain
from lifeos.config import Settings
from lifeos.db import Memory


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # don't log URLs containing the bot token

    settings = Settings()
    if not settings.telegram_token:
        sys.exit("TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and fill it in.")
    if not settings.allowed_user_ids:
        logging.warning("ALLOWED_USER_IDS is empty: anyone who finds this bot can use it.")

    bot = LifeOSBot(settings, Memory(settings.db_path), Brain(settings))
    bot.build().run_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
