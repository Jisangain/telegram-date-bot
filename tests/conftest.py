import itertools
import time

import pytest

from bot.app import App, create_dispatcher
from bot.config import Config
from bot.db import DB
from tests.fake import FakeTelegram

BOT1, BOT2, BOT3 = 1111, 2222, 3333
ADMIN = 900


class Harness:
    """Three bots sharing one database, driven by fake updates."""

    def __init__(self, tmp_path, **cfg):
        self.tg = FakeTelegram()
        self.bots = {i: self.tg.bot(i) for i in (BOT1, BOT2, BOT3)}
        self.cfg = Config(tokens=(), admin_ids=frozenset({ADMIN}), data_dir=tmp_path, **cfg)
        self.ids = itertools.count(1)
        self.names: dict[int, str] = {}
        self.now = 1_000_000.0
        self.step = 10.0               # seconds the clock moves on each time a message is counted

    def _clock(self):
        self.now += self.step
        return self.now

    async def start(self):
        self.db = await DB.open(self.cfg.data_dir / "test.db")
        self.db.clock = self._clock
        self.app = App(self.cfg, self.db, list(self.bots.values()))
        await self.app.prepare()
        self.dp = create_dispatcher(self.app)

    async def restart(self):
        """Like stopping the server and starting it again: only what's on disk survives."""
        await self.db.close()
        await self.start()

    def _from(self, uid):
        return {"id": uid, "is_bot": False, "first_name": self.names.get(uid, f"User{uid}")}

    def _message(self, uid, **fields):
        return {"message_id": next(self.ids), "date": int(time.time()),
                "chat": {"id": uid, "type": "private"}, "from": self._from(uid), **fields}

    async def _feed(self, bot_id, update):
        update["update_id"] = next(self.ids)
        await self.dp.feed_raw_update(self.bots[bot_id], update)

    async def send(self, bot_id, uid, text=None, **fields) -> int:
        msg = self._message(uid, **({"text": text} if text is not None else {}), **fields)
        await self._feed(bot_id, {"message": msg})
        return msg["message_id"]

    async def send_photo(self, bot_id, uid, **fields) -> int:
        n = next(self.ids)
        photo = [{"file_id": f"file-{bot_id}-in{n}", "file_unique_id": f"in{n}", "width": 800, "height": 800,
                  "file_size": 50_000}]
        return await self.send(bot_id, uid, photo=photo, **fields)

    async def send_photo_sizes(self, bot_id, uid, *widths) -> list[str]:
        """A photo in several sizes, smallest first. Returns the file IDs."""
        n = next(self.ids)
        ids = [f"file-{bot_id}-in{n}-{w}" for w in widths]
        await self.send(bot_id, uid, photo=[{"file_id": i, "file_unique_id": i, "width": w, "height": w}
                                            for i, w in zip(ids, widths)])
        return ids

    async def block_bot(self, bot_id, uid):
        """The user blocks a bot: Telegram refuses it from now on, and tells the bot."""
        self.tg.blocked.add((bot_id, uid))
        await self._feed(bot_id, {"my_chat_member": {
            "chat": {"id": uid, "type": "private"}, "from": self._from(uid), "date": int(time.time()),
            "old_chat_member": {"status": "member", "user": {"id": bot_id, "is_bot": True, "first_name": "bot"}},
            "new_chat_member": {"status": "kicked", "until_date": 0,
                                "user": {"id": bot_id, "is_bot": True, "first_name": "bot"}}}})

    async def edit(self, bot_id, uid, message_id, text):
        msg = self._message(uid, text=text, edit_date=int(time.time()))
        msg["message_id"] = message_id
        await self._feed(bot_id, {"edited_message": msg})

    async def press(self, bot_id, uid, data, old=False):
        """old=True: a button on a message Telegram no longer shares (it arrives with date 0)."""
        msg = {"message_id": next(self.ids), "date": int(time.time()), "chat": {"id": uid, "type": "private"},
               "from": {"id": bot_id, "is_bot": True, "first_name": "bot"}, "text": "buttons"}
        if old:
            msg = {"message_id": msg["message_id"], "date": 0, "chat": msg["chat"]}
        await self._feed(bot_id, {"callback_query": {"id": str(next(self.ids)), "from": self._from(uid),
                                                     "chat_instance": "x", "data": data, "message": msg}})

    async def onboard(self, bot_id, uid, name, gender="f", dob="21/04/2000", country="India"):
        self.names[uid] = name
        await self.send(bot_id, uid, "/start")
        await self.press(bot_id, uid, "ok:name")
        await self.send(bot_id, uid, dob)
        await self.press(bot_id, uid, f"g:{gender}")
        await self.send_photo(bot_id, uid)
        await self.send(bot_id, uid, country)
        code = {"India": "IN", "Bangladesh": "BD", "Nepal": "NP"}[country]
        await self.press(bot_id, uid, f"c:{code}")
        user = await self.db.get_user(uid)
        assert user.status == "active", user
        return user


@pytest.fixture
async def h(tmp_path):
    harness = Harness(tmp_path)
    await harness.start()
    yield harness
    await harness.db.close()
