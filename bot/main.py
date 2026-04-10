"""Main entry point — configures and starts the Telegram bot."""

import logging
import sys

from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    filters,
)

from bot.config import config
from bot.handlers import (
    cmd_start,
    cmd_help,
    cmd_examples,
    handle_math_message,
)


def setup_logging() -> None:
    """Configure logging with readable format."""
    logging.basicConfig(
        level=getattr(logging, config.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(name)-20s | %(levelname)-7s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # Suppress noisy libraries
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def main() -> None:
    """Build and run the bot."""
    setup_logging()
    logger = logging.getLogger(__name__)

    # Validate config
    errors = config.validate()
    if errors:
        for err in errors:
            logger.error("Config error: %s", err)
        print("\n❌ Ошибка конфигурации:")
        for err in errors:
            print(f"   • {err}")
        print("\nСоздайте файл .env на основе .env.example и заполните значения.")
        sys.exit(1)

    logger.info("Starting Math Solver Bot...")
    logger.info("LLM model: %s", config.llm_model)
    logger.info("LLM base URL: %s", config.llm_base_url)

    # Build the application
    app = ApplicationBuilder().token(config.telegram_token).build()

    # Register handlers
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("examples", cmd_examples))

    # Math message handler (any text that is not a command)
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_math_message)
    )

    logger.info("Bot is running! Press Ctrl+C to stop.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
