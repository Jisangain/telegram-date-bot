"""Run all the bots in one process: python -m bot"""
import asyncio
import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from .app import ALLOWED_UPDATES, App, create_dispatcher
from .config import load
from .db import DB


async def main() -> None:
    cfg = load()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db = await DB.open(cfg.data_dir / "telegram-date.db")
    bots = [Bot(t, default=DefaultBotProperties(parse_mode=ParseMode.HTML)) for t in cfg.tokens]
    app = App(cfg, db, bots)
    try:
        await app.prepare()
        logging.info("running %d bots: %s", len(bots), ", ".join("@" + u for u in app.usernames))
        await create_dispatcher(app).start_polling(*bots, allowed_updates=ALLOWED_UPDATES)
    finally:
        await db.close()
        for bot in bots:
            await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
