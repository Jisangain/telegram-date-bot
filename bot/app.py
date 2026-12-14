"""The shared pieces: the bots, the database, and how a message reaches a person through
whichever of our bots they use."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, TypeVar

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.exceptions import (TelegramAPIError, TelegramBadRequest, TelegramForbiddenError,
                                TelegramNetworkError, TelegramRetryAfter)
from aiogram.types import BotCommand, ErrorEvent, FSInputFile, Message, PhotoSize, ReplyKeyboardRemove, Update
from aiohttp import ClientError

from . import images, texts
from .config import Config
from .db import DB
from .models import User

log = logging.getLogger(__name__)
T = TypeVar("T")

COMMANDS = [
    ("find", "Meet someone"), ("next", "End this chat and find someone new"),
    ("stop", "End the chat or stop searching"), ("report", "End the chat and report the person"),
    ("profile", "Your photo, country and name"), ("help", "How it works"),
    ("privacy", "What we store"), ("delete", "Delete your account"),
]
ALLOWED_UPDATES = ["message", "edited_message", "callback_query", "my_chat_member"]


class DeliveryFailed(Exception):
    """Telegram kept refusing for now (rate limit, network). Not the same as the person being
    unreachable: try again later, don't end anything."""


class FileUnavailable(Exception):
    """Telegram didn't hand over a file someone sent. Nothing is wrong with the file itself."""


FILE_TIMEOUT = 15        # seconds to wait for getFile, which normally answers in under one
DOWNLOAD_TIMEOUT = 30


async def fetch(bot: Bot, *file_ids: str) -> bytes:
    """Downloads the first of these files Telegram will give us, trying them in order. The same ID
    can be listed twice to retry it. getFile sometimes hangs, so each try has a short limit."""
    last: Exception | None = None
    for file_id in file_ids:
        try:
            file = await bot.get_file(file_id, request_timeout=FILE_TIMEOUT)
            return (await bot.download_file(file.file_path, timeout=DOWNLOAD_TIMEOUT)).getvalue()
        except (TelegramAPIError, ClientError, TimeoutError) as e:
            last = e
            log.warning("bot %s couldn't fetch a file: %s: %s", bot.id, type(e).__name__, e)
    raise FileUnavailable from last


class App:
    def __init__(self, cfg: Config, db: DB, bots: list[Bot]):
        self.cfg = cfg
        self.db = db
        self.bots: dict[int, Bot] = {b.id: b for b in bots}
        self.photos = cfg.data_dir / "photos"
        self.usernames: list[str] = []

    async def prepare(self) -> None:
        """Learn the bots' usernames (for /help) and set the command menu in each."""
        commands = [BotCommand(command=c, description=d) for c, d in COMMANDS]
        for bot in self.bots.values():
            me = await bot.me()
            self.usernames.append(me.username)
            await bot.set_my_commands(commands)

    async def deliver(self, uid: int, send: Callable[[Bot], Awaitable[T]]) -> tuple[Bot, T] | None:
        """Runs send(bot) with the bot this person used last, falling back to the other bots they've
        started. None only if none of them can reach the person (they blocked them all). Raises
        DeliveryFailed if Telegram keeps saying "slow down" or the network keeps failing."""
        transient: Exception | None = None
        for bot_id in await self.db.delivery_bots(uid):
            bot = self.bots.get(bot_id)
            if bot is None:
                continue                       # a bot no longer in BOT_TOKENS
            for attempt in range(3):
                try:
                    return bot, await send(bot)
                except TelegramRetryAfter as e:
                    transient = e
                    if attempt < 2:
                        await asyncio.sleep(min(e.retry_after, 30))
                except TelegramNetworkError as e:
                    transient = e
                    if attempt < 2:
                        await asyncio.sleep(1)
                except TelegramForbiddenError:
                    await self.db.set_blocked(uid, bot_id, True)
                    break
                except TelegramBadRequest as e:
                    if "chat not found" not in e.message.lower():
                        raise
                    await self.db.set_blocked(uid, bot_id, True)
                    break
        if transient is not None:
            raise DeliveryFailed from transient
        return None

    async def send_photo(self, bot: Bot, chat_id: int, owner: User, level: int, **kwargs) -> Message:
        """owner's photo at a blur level, through this bot: the bot's cached copy if it has one,
        otherwise uploaded from disk (and the new file ID remembered for that bot)."""
        file_id = await self.db.photo_file(owner.id, owner.photo_version, level, bot.id)
        if file_id:
            try:
                return await bot.send_photo(chat_id, file_id, **kwargs)
            except TelegramBadRequest:
                pass
        path = images.path(self.photos, owner.id, owner.photo_version, level)
        if not path.exists():
            log.warning("photo missing for user %s", owner.id)
            return await bot.send_message(chat_id, kwargs.get("caption") or "📷", **{
                k: v for k, v in kwargs.items() if k in ("reply_markup", "protect_content")})
        msg = await bot.send_photo(chat_id, FSInputFile(path), **kwargs)
        await self.db.save_photo_file(owner.id, owner.photo_version, level, bot.id, msg.photo[-1].file_id)
        return msg

    async def set_photo(self, bot: Bot, user: User, sizes: list[PhotoSize]) -> User:
        """sizes: the same photo, smallest first, as Telegram sends it. Uses the largest, or the next
        one down if Telegram won't give us that."""
        best, smaller = sizes[-1], sizes[-2:-1]
        raw = await fetch(bot, best.file_id, best.file_id, *(s.file_id for s in smaller if s.width >= 300))
        version = user.photo_version + 1
        await asyncio.to_thread(images.make_levels, raw, self.photos, user.id, version,
                                self.cfg.blur_strong, self.cfg.blur_light)
        user = await self.db.set_photo(user.id, version)
        await asyncio.to_thread(images.prune, self.photos, user.id, version)
        return user

    async def tell(self, uid: int, text: str, **kwargs) -> bool:
        """A notice from the bot. False if it couldn't be delivered (it isn't retried later)."""
        try:
            return await self.deliver(uid, lambda b: b.send_message(uid, text, **kwargs)) is not None
        except DeliveryFailed:
            log.warning("couldn't tell user %s something, Telegram kept refusing", uid)
            return False

    async def notify_admins(self, text: str, **kwargs) -> None:
        for admin in self.cfg.admin_ids:
            await self.tell(admin, text, **kwargs)


class KeyedLocks:
    """One lock per person, so their updates are handled one at a time and in order."""

    def __init__(self):
        self._locks: dict[int, asyncio.Lock] = {}
        self._waiting: dict[int, int] = {}

    @asynccontextmanager
    async def hold(self, key: int):
        lock = self._locks.setdefault(key, asyncio.Lock())
        self._waiting[key] = self._waiting.get(key, 0) + 1
        try:
            async with lock:
                yield
        finally:
            self._waiting[key] -= 1
            if not self._waiting[key]:
                del self._waiting[key], self._locks[key]


class Gate(BaseMiddleware):
    """Runs before every update: private chats only, one update per person at a time, records
    which bot they're using, and stops anyone under 18 or banned."""

    def __init__(self, app: App):
        self.app = app
        self.locks = KeyedLocks()

    async def __call__(self, handler, update: Update, data: dict[str, Any]):
        bot: Bot = data["bot"]
        if update.my_chat_member:
            m = update.my_chat_member
            if m.chat.type == "private":
                async with self.locks.hold(m.from_user.id):
                    await self.app.db.set_blocked(m.from_user.id, bot.id, m.new_chat_member.status == "kicked")
            return None
        msg = update.message or update.edited_message
        cb = update.callback_query
        if msg is not None:
            tg, chat_type = msg.from_user, msg.chat.type
        elif cb is not None:
            tg, chat_type = cb.from_user, (cb.message.chat.type if cb.message else "private")
        else:
            return None
        if tg is None or tg.is_bot or chat_type != "private":
            return None
        async with self.locks.hold(tg.id):
            user = await self.app.db.touch(tg.id, bot.id)
            if user.status in ("underage", "banned"):
                text = texts.UNDERAGE if user.status == "underage" else texts.BANNED
                if cb is not None:
                    await cb.answer(text, show_alert=True)
                elif update.message is not None:
                    await update.message.answer(text, reply_markup=ReplyKeyboardRemove())
                return None
            data["user"] = user
            return await handler(update, data)


async def on_error(event: ErrorEvent, bot: Bot) -> None:
    """The safety net: anything a handler didn't expect is logged, and the person is told instead of
    being left waiting."""
    log.error("update %s failed", event.update.update_id, exc_info=event.exception)
    msg, cb = event.update.message, event.update.callback_query
    try:
        if cb is not None:
            await bot.send_message(cb.from_user.id, texts.FAILED)
        elif msg is not None and msg.chat.type == "private":
            await bot.send_message(msg.chat.id, texts.FAILED)
    except TelegramAPIError as e:
        log.warning("couldn't tell them about it: %s", e)


def create_dispatcher(app: App) -> Dispatcher:
    from .handlers import make_router

    dp = Dispatcher(app=app)
    dp.errors.register(on_error)
    dp.update.outer_middleware(Gate(app))
    dp.include_router(make_router())
    return dp
