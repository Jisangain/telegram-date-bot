"""A stand-in for the Telegram Bot API: records every call each bot makes and answers like
Telegram would. Like the real thing, a file ID only works in the bot that created it."""
from __future__ import annotations

import itertools
from datetime import datetime, timezone
from io import BytesIO

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter
from aiogram.methods import (CopyMessage, GetChat, GetFile, GetMe, GetUserProfilePhotos, SendMessage,
                             SendPhoto, TelegramMethod)
from aiogram.types import (AcceptedGiftTypes, Birthdate, Chat, ChatFullInfo, File, Message, MessageId, PhotoSize,
                           User, UserProfilePhotos)
from PIL import Image


def jpeg(color=(200, 120, 90), size=(900, 1200)) -> bytes:
    buf = BytesIO()
    img = Image.new("RGB", size, color)
    for x in range(0, size[0], 60):                       # some detail, so blur makes a difference
        img.paste((20, 20, 20), (x, 0, x + 20, size[1]))
    img.save(buf, "JPEG")
    return buf.getvalue()


class FakeTelegram:
    def __init__(self):
        self.calls: list[tuple[int, TelegramMethod]] = []
        self.ids = itertools.count(1000)
        self.birthdays: dict[int, tuple[int, int, int | None]] = {}
        self.profile_photo: set[int] = set()
        self.blocked: set[tuple[int, int]] = set()       # (bot id, user id)
        self.flooded: set[tuple[int, int]] = set()       # (bot id, user id): always "slow down"
        self.broken_photos_to: set[int] = set()          # users every photo to fails for
        self.hanging_files: set[str] = set()             # file IDs getFile never answers for
        self.hanging_downloads = False
        self.image = jpeg()

    def bot(self, bot_id: int) -> Bot:
        return Bot(f"{bot_id}:{'A' * 35}", session=FakeSession(self),
                   default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    def sent(self, user_id: int, bot_id: int | None = None, kind=None):
        """Calls that sent something to this user (optionally only through one bot)."""
        return [m for b, m in self.calls
                if getattr(m, "chat_id", None) == user_id and (bot_id is None or b == bot_id)
                and (kind is None or isinstance(m, kind))]

    def texts(self, user_id: int) -> list[str]:
        return [getattr(m, "text", None) or getattr(m, "caption", None) or "" for m in self.sent(user_id)]

    def clear(self):
        self.calls.clear()


class FakeSession(BaseSession):
    def __init__(self, tg: FakeTelegram):
        super().__init__()
        self.tg = tg

    async def close(self):
        pass

    def _message(self, chat_id: int, **fields) -> Message:
        return Message(message_id=next(self.tg.ids), date=datetime.now(timezone.utc),
                       chat=Chat(id=chat_id, type="private"), **fields)

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout=None):
        tg = self.tg
        tg.calls.append((bot.id, method))
        chat_id = getattr(method, "chat_id", None)
        if chat_id is not None and (bot.id, chat_id) in tg.blocked:
            raise TelegramForbiddenError(method=method, message="Forbidden: bot was blocked by the user")
        if chat_id is not None and (bot.id, chat_id) in tg.flooded:
            raise TelegramRetryAfter(method=method, message="Too Many Requests: retry after 0", retry_after=0)
        if isinstance(method, SendPhoto) and chat_id in tg.broken_photos_to:
            raise TelegramBadRequest(method=method, message="Bad Request: IMAGE_PROCESS_FAILED")
        if isinstance(method, GetMe):
            return User(id=bot.id, is_bot=True, first_name="bot", username=f"bot{bot.id}")
        if isinstance(method, GetChat):
            b = tg.birthdays.get(method.chat_id)
            return ChatFullInfo(id=method.chat_id, type="private", accent_color_id=0, max_reaction_count=0,
                                accepted_gift_types=AcceptedGiftTypes(unlimited_gifts=False, limited_gifts=False,
                                                                      unique_gifts=False, premium_subscription=False,
                                                                      gifts_from_channels=False),
                                birthdate=Birthdate(day=b[0], month=b[1], year=b[2]) if b else None)
        if isinstance(method, GetUserProfilePhotos):
            if method.user_id in tg.profile_photo:
                p = PhotoSize(file_id=f"file-{bot.id}-avatar", file_unique_id="avatar", width=640, height=640)
                return UserProfilePhotos(total_count=1, photos=[[p]])
            return UserProfilePhotos(total_count=0, photos=[])
        if isinstance(method, GetFile):
            self._check_file(bot, method, method.file_id)
            if method.file_id in tg.hanging_files:
                raise TelegramNetworkError(method=method, message="Request timeout error")
            return File(file_id=method.file_id, file_unique_id=method.file_id, file_path=f"files/{method.file_id}")
        if isinstance(method, SendPhoto):
            if isinstance(method.photo, str):
                self._check_file(bot, method, method.photo)
            n = next(tg.ids)
            photo = [PhotoSize(file_id=f"file-{bot.id}-{n}", file_unique_id=f"u{n}", width=640, height=640)]
            return self._message(chat_id, photo=photo, caption=method.caption)
        if isinstance(method, SendMessage):
            return self._message(chat_id, text=method.text)
        if isinstance(method, CopyMessage):
            return MessageId(message_id=next(tg.ids))
        if type(method).__name__.startswith(("Send", "Edit")):
            return self._message(chat_id or 0)
        return True                                   # answers, deletes, set_my_commands ...

    @staticmethod
    def _check_file(bot: Bot, method, file_id: str):
        if not file_id.startswith(f"file-{bot.id}-"):
            raise TelegramBadRequest(method=method, message="Bad Request: wrong file identifier/HTTP URL specified")

    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        if self.tg.hanging_downloads:
            raise TimeoutError
        yield self.tg.image
