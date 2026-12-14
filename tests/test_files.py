"""When Telegram doesn't hand over a file, or something unexpected breaks, the person is told."""
from aiogram.methods import GetFile, SendPhoto

from bot import texts
from tests.conftest import BOT1, BOT2

A, B = 501, 502


async def to_photo_step(h, uid=A):
    await h.send(BOT1, uid, "/start")
    await h.press(BOT1, uid, "ok:name")
    await h.send(BOT1, uid, "21/04/2000")
    await h.press(BOT1, uid, "g:m")
    h.tg.clear()


def asked_for(h):
    return [m.file_id for _, m in h.tg.calls if isinstance(m, GetFile)]


async def test_photo_is_acknowledged_first(h):
    await to_photo_step(h)
    await h.send_photo_sizes(BOT1, A, 90, 320, 800)
    assert h.tg.texts(A) == [texts.PHOTO_CHECKING, texts.PHOTO_PREVIEW, texts.COUNTRY_ASK]
    assert len(asked_for(h)) == 1


async def test_photo_falls_back_to_a_smaller_size(h):
    await to_photo_step(h)
    n = next(h.ids) + 1                       # the next photo's number
    h.tg.hanging_files.add(f"file-{BOT1}-in{n}-800")
    ids = await h.send_photo_sizes(BOT1, A, 90, 320, 800)
    assert asked_for(h) == [ids[2], ids[2], ids[1]]
    assert (await h.db.get_user(A)).photo_version == 1


async def test_photo_telegram_wont_give_us_gets_an_answer_and_can_be_resent(h):
    await to_photo_step(h)
    n = next(h.ids) + 1
    h.tg.hanging_files.update(f"file-{BOT1}-in{n}-{w}" for w in (90, 320, 800))
    ids = await h.send_photo_sizes(BOT1, A, 90, 320, 800)
    assert h.tg.texts(A)[-1] == texts.PHOTO_UNAVAILABLE
    assert ids[0] not in asked_for(h)         # too small to be a useful profile photo
    assert (await h.db.get_user(A)).photo_version == 0
    await h.send_photo(BOT1, A)
    assert h.tg.texts(A)[-1] == texts.COUNTRY_ASK


async def test_a_stalled_download_is_not_called_a_bad_photo(h):
    await to_photo_step(h)
    h.tg.hanging_downloads = True
    await h.send_photo(BOT1, A)
    assert h.tg.texts(A)[-1] == texts.PHOTO_UNAVAILABLE


async def test_a_photo_that_really_is_unreadable_still_says_so(h):
    await to_photo_step(h)
    h.tg.image = b"not an image"
    await h.send_photo(BOT1, A)
    assert h.tg.texts(A)[-1] == texts.PHOTO_BAD


async def test_chat_media_telegram_wont_give_us_keeps_the_chat(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    await h.send(BOT1, A, "/find")
    await h.send(BOT2, B, "/find")
    await h.db._c.execute("UPDATE chats SET stage = 2")
    h.tg.hanging_downloads = True
    h.tg.clear()
    await h.send_photo(BOT1, A)
    assert h.tg.texts(A)[-1] == texts.NOT_DELIVERED
    assert h.tg.sent(B, kind=SendPhoto) == [] and len(asked_for(h)) == 2
    assert await h.db.active_chat(A) is not None


async def test_unexpected_errors_get_a_reply(h, monkeypatch):
    await h.onboard(BOT1, A, "Arjun")

    async def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(h.db, "search", boom)
    await h.send(BOT1, A, "/find")
    assert h.tg.texts(A)[-1] == texts.FAILED
    monkeypatch.setattr(h.app, "send_photo", boom)
    monkeypatch.setattr(h.db, "get_chat", boom)
    h.tg.clear()
    await h.press(BOT1, A, "x:b:1")
    assert h.tg.texts(A) == [texts.FAILED]
