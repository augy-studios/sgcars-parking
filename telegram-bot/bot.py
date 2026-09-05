"""Entry point for the SG Car Parking Finder Telegram bot.

Run it directly for normal operation:

    python bot.py

Or push the command list to Telegram without starting the bot loop:

    python bot.py --sync-commands
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys

from telethon import TelegramClient
from telethon.tl.functions.bots import SetBotCommandsRequest
from telethon.tl.types import BotCommand, BotCommandScopeDefault

import storage
from config import ConfigError, load_config
from datamall import DataMall
from handlers import COMMAND_HELP, Bot
from scheduler import Scheduler
from supabase_api import Supabase

log = logging.getLogger("sgcarpark")


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    logging.getLogger("telethon").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def bot_commands() -> list[BotCommand]:
    return [
        BotCommand(command=name.lstrip("/"), description=description)
        for name, description in COMMAND_HELP
    ]


async def push_commands(client: TelegramClient) -> None:
    await client(SetBotCommandsRequest(
        scope=BotCommandScopeDefault(), lang_code="en", commands=bot_commands(),
    ))
    log.info("Pushed %d commands to Telegram", len(bot_commands()))


async def run(sync_commands_only: bool = False) -> int:
    config = load_config()
    setup_logging(config.log_level)

    storage.connect(config.database_path)
    supabase = Supabase(config.supabase_url, config.supabase_service_key)
    datamall = DataMall(config.lta_account_key, config.nominatim_user_agent)

    client = TelegramClient(
        str(config.session_path), config.api_id, config.api_hash,
        connection_retries=None, retry_delay=5, auto_reconnect=True,
    )

    stopping = asyncio.Event()
    scheduler: Scheduler | None = None

    try:
        await client.start(bot_token=config.bot_token)
        me = await client.get_me()
        log.info("Signed in as @%s (id %s)", me.username, me.id)

        if sync_commands_only:
            await push_commands(client)
            return 0

        bot = Bot(client, config, supabase, datamall)
        bot.register()

        scheduler = Scheduler(bot, supabase, datamall)
        scheduler.start()

        log.info("Web app %s", config.webapp_url)
        log.info("Deep link base %s", config.start_link_base)
        log.info("Persistent buttons on file: %d", storage.button_count())
        log.info("Ready. Press Ctrl+C to stop.")

        loop = asyncio.get_running_loop()
        for sig in (getattr(signal, "SIGINT", None), getattr(signal, "SIGTERM", None)):
            if sig is None:
                continue
            try:
                loop.add_signal_handler(sig, stopping.set)
            except NotImplementedError:
                # Windows does not support add_signal_handler for all signals.
                signal.signal(sig, lambda *_: stopping.set())

        disconnected = asyncio.create_task(client.run_until_disconnected())
        stopped = asyncio.create_task(stopping.wait())
        await asyncio.wait({disconnected, stopped},
                           return_when=asyncio.FIRST_COMPLETED)
        for task in (disconnected, stopped):
            task.cancel()
        return 0
    finally:
        log.info("Shutting down")
        if scheduler is not None:
            await scheduler.stop()
        await datamall.aclose()
        await supabase.aclose()
        if client.is_connected():
            await client.disconnect()
        storage.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="SG Car Parking Finder bot")
    parser.add_argument(
        "--sync-commands", action="store_true",
        help="push the command list to Telegram and exit",
    )
    args = parser.parse_args()
    try:
        return asyncio.run(run(sync_commands_only=args.sync_commands))
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
