"""Entry point: python run.py"""

import asyncio
import logging
import sys

from pydantic import ValidationError

from app.core.config import get_settings
from app.core.logging import setup_logging


def main() -> None:
    try:
        settings = get_settings()
    except ValidationError as exc:
        print("Configuration error. Check your .env file (copy it from .env.example):")
        print(exc)
        sys.exit(1)

    setup_logging(settings.log_level, settings.log_path)

    if settings.is_sqlite:
        # Make sure the folder for the SQLite file exists.
        from pathlib import Path

        db_path = settings.database_url.split("///", 1)[-1]
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    from app.bot.main import run_bot

    try:
        asyncio.run(run_bot(settings))
    except (KeyboardInterrupt, SystemExit):
        logging.getLogger(__name__).info("interrupted")


if __name__ == "__main__":
    main()
