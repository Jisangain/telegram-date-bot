from dataclasses import replace
from datetime import date

from aiogram.methods import (EditMessageText, GetFile, SendMessage, SendPhoto)
from aiogram.types import FSInputFile

from bot import images, texts
from bot.models import today
from tests.conftest import ADMIN, BOT1, BOT2, BOT3

A, B, C = 501, 502, 503


def last_text(h, uid, bot_id=None):
    sent = h.tg.sent(uid, bot_id)
    assert sent, f"nothing was sent to {uid}"
    m = sent[-1]
    return getattr(m, "text", None) or getattr(m, "caption", None)


def buttons(method):
    return [b.callback_data for row in method.reply_markup.inline_keyboard for b in row]


async def match(h, a=A, b=B):
    await h.send(BOT1, a, "/find")
    await h.send(BOT2, b, texts.BTN_FIND)
    chat = await h.db.active_chat(a)
    assert chat and chat.has(b)
    return chat


# ---- signing up ------------------------------------------------------------------------------

async def test_signup_carries_on_in_another_bot(h):
    h.names[A] = "Asha Rao"
    await h.send(BOT1, A, "/start")
    assert "This app will use your name: <b>Asha Rao</b>" in last_text(h, A, BOT1)
    await h.press(BOT1, A, "ok:name")

    await h.send(BOT2, A, "/start")                    # a different bot picks up where BOT1 left off
    assert last_text(h, A, BOT2) == texts.DOB_ASK
    await h.send(BOT2, A, "21/04/2000")
    assert last_text(h, A, BOT2) == texts.GENDER_ASK
    await h.press(BOT3, A, "g:f")
    assert last_text(h, A, BOT3).startswith(texts.PHOTO_ASK)
    await h.send_photo(BOT1, A)
    preview, ask = h.tg.sent(A, BOT1)[-2:]
    assert isinstance(preview, SendPhoto) and preview.caption == texts.PHOTO_PREVIEW
    assert ask.text == texts.COUNTRY_ASK
    await h.send(BOT2, A, "bharat")
    pick = h.tg.sent(A, BOT2)[-1]
    assert pick.text == texts.COUNTRY_PICK and buttons(pick) == ["c:IN", "c:no"]
    await h.press(BOT2, A, "c:IN")

    user = await h.db.get_user(A)
    assert (user.status, user.name, user.dob, user.gender, user.country, user.country_verified) == \
        ("active", "Asha Rao", date(2000, 4, 21), "f", "IN", False)
    for level in (images.STRONG, images.LIGHT, images.CLEAR):
        assert images.path(h.app.photos, A, user.photo_version, level).exists()
    assert "unverified" in last_text(h, A, BOT2)


async def test_under_18_is_final_in_every_bot(h):
    await h.send(BOT1, A, "/start")
    await h.press(BOT1, A, "ok:name")
    t = today()
    await h.send(BOT1, A, f"{t.day:02d}/{t.month:02d}/{t.year - 17}")
    assert last_text(h, A) == texts.UNDERAGE
    for bot_id, text in ((BOT2, "/start"), (BOT3, "01/01/1990"), (BOT1, "/find")):
        await h.send(bot_id, A, text)
        assert last_text(h, A, bot_id) == texts.UNDERAGE
    assert (await h.db.get_user(A)).status == "underage"


async def test_turning_18_today_is_allowed(h):
    t = today()
    if (t.month, t.day) == (2, 29):
        return
    await h.onboard(BOT1, A, "Asha", dob=f"{t.day:02d}/{t.month:02d}/{t.year - 18}")


async def test_telegram_birthday_is_used_when_visible(h):
    h.tg.birthdays[A] = (1, 2, 1999)
    await h.send(BOT1, A, "/start")
    await h.press(BOT1, A, "ok:name")
    prompt = h.tg.sent(A, BOT1)[-1]
    assert "01/02/1999" in prompt.text and buttons(prompt) == ["ok:dob"]
    await h.send(BOT1, A, "05/05/1990")                # can't type another date instead
    assert texts.DOB_USE_TELEGRAM in h.tg.texts(A)
    assert (await h.db.get_user(A)).dob is None
    await h.press(BOT1, A, "ok:dob")
    assert (await h.db.get_user(A)).dob == date(1999, 2, 1)


async def test_under_18_telegram_birthday_blocks_at_once(h):
    h.tg.birthdays[A] = (1, 1, today().year - 16)
    await h.send(BOT1, A, "/start")
    await h.press(BOT1, A, "ok:name")
    assert last_text(h, A) == texts.UNDERAGE
    assert (await h.db.get_user(A)).status == "underage"


async def test_bad_birthdays_are_refused(h):
    await h.send(BOT1, A, "/start")
    await h.press(BOT1, A, "ok:name")
    for bad in ("31/02/2000", "2000-04-21", "hello", "01/01/1880", f"01/01/{today().year + 1}"):
        await h.send(BOT1, A, bad)
        assert last_text(h, A) == texts.DOB_BAD
    assert (await h.db.get_user(A)).dob is None


async def test_telegram_profile_picture_can_be_used(h):
    h.tg.profile_photo.add(A)
    await h.send(BOT1, A, "/start")
    await h.press(BOT1, A, "ok:name")
    await h.send(BOT1, A, "01/01/1995")
    await h.press(BOT1, A, "g:m")
    assert buttons(h.tg.sent(A, BOT1)[-1]) == ["ph:tg"]
    await h.press(BOT1, A, "ph:tg")
    assert (await h.db.get_user(A)).photo_version == 1
    assert last_text(h, A) == texts.COUNTRY_ASK


async def test_live_location_verifies_the_country_but_a_pin_does_not(h):
    await h.send(BOT1, A, "/start")
    await h.press(BOT1, A, "ok:name")
    await h.send(BOT1, A, "01/01/1995")
    await h.press(BOT1, A, "g:m")
    await h.send_photo(BOT1, A)
    await h.send(BOT1, A, location={"latitude": 23.81, "longitude": 90.41})
    assert last_text(h, A) == texts.LOCATION_STATIC
    await h.send(BOT1, A, location={"latitude": 23.81, "longitude": 90.41, "live_period": 900})
    user = await h.db.get_user(A)
    assert (user.status, user.country, user.country_verified) == ("active", "BD", True)
    assert "✅ verified" in last_text(h, A)


# ---- chatting --------------------------------------------------------------------------------

async def test_match_chat_and_reveal_across_bots(h):
    await h.onboard(BOT1, A, "Arjun", gender="m")
    await h.onboard(BOT2, B, "Bina", gender="f", country="Nepal")
    await h.send(BOT1, A, "/find")
    assert last_text(h, A) == texts.SEARCHING
    h.tg.clear()
    await h.send(BOT2, B, texts.BTN_FIND)
    chat = await h.db.active_chat(A)
    card_a, = h.tg.sent(A, BOT1, SendPhoto)
    card_b, = h.tg.sent(B, BOT2, SendPhoto)
    assert chat.alias(B) in card_a.caption and "Female · " in card_a.caption and "Nepal" in card_a.caption
    assert chat.alias(A) in card_b.caption and "Male · " in card_b.caption
    assert "Bina" not in card_a.caption and "Arjun" not in card_b.caption
    assert card_a.protect_content and card_b.protect_content

    h.tg.clear()
    await h.send(BOT1, A, "hello <b>there</b>")        # A writes in BOT1, B reads in BOT2
    relayed, = h.tg.sent(B)
    assert relayed.text == "hello <b>there</b>" and relayed.parse_mode is None and relayed.protect_content
    assert h.tg.calls[-1][0] == BOT2

    h.tg.clear()
    await h.send_photo(BOT1, A)                       # no photos before the reveal
    assert h.tg.sent(B) == [] and "Only text for now" in last_text(h, A)

    for i in range(9):
        await h.send(BOT1, A, f"a{i}")
        await h.send(BOT2, B, f"b{i}")
    assert (await h.db.active_chat(A)).stage == 0
    h.tg.clear()
    await h.send(BOT2, B, "b9")                        # both have now sent 10
    lighter_a = [m for m in h.tg.sent(A, BOT1, SendPhoto)]
    lighter_b = [m for m in h.tg.sent(B, BOT2, SendPhoto)]
    assert len(lighter_a) == len(lighter_b) == 1 and "a little clearer" in lighter_a[0].caption
    assert (await h.db.active_chat(A)).stage == 1
    assert not any("Bina" in t or "Arjun" in t for t in h.tg.texts(A) + h.tg.texts(B))

    for i in range(10, 20):
        await h.send(BOT1, A, f"a{i}")
        await h.send(BOT2, B, f"b{i}")
    chat = await h.db.active_chat(A)
    assert (chat.stage, chat.sent_a, chat.sent_b) == (2, 20, 20)
    assert "is <b>Bina</b>" in [m for m in h.tg.sent(A, BOT1, SendPhoto)][-1].caption
    assert "is <b>Arjun</b>" in [m for m in h.tg.sent(B, BOT2, SendPhoto)][-1].caption

    h.tg.clear()
    await h.send_photo(BOT1, A)                       # now photos pass, re-uploaded across bots
    photo, = h.tg.sent(B, BOT2, SendPhoto)
    assert not isinstance(photo.photo, str)
    assert any(b == BOT1 and isinstance(m, GetFile) for b, m in h.tg.calls)


async def test_photo_uploads_are_reused_per_bot(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    h.tg.clear()
    await h.send(BOT1, A, "/profile")
    await h.send(BOT1, A, "/profile")
    first, second = h.tg.sent(A, BOT1, SendPhoto)
    assert isinstance(first.photo, FSInputFile) and second.photo.startswith(f"file-{BOT1}-")


async def test_replies_and_edits_reach_the_other_copy(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    await match(h)
    h.tg.clear()
    a_msg = await h.send(BOT1, A, "hi")
    assert h.tg.sent(B, BOT2, SendMessage)[-1].text == "hi"
    links = await h.db.peer_message(A, BOT1, a_msg)
    assert links and links[0] == BOT2
    await h.send(BOT2, B, "hey you", reply_to_message={
        "message_id": links[1], "date": 0, "chat": {"id": B, "type": "private"}, "text": "hi"})
    back = h.tg.sent(A, BOT1, SendMessage)[-1]
    assert back.text == "hey you" and back.reply_parameters.message_id == a_msg

    await h.edit(BOT1, A, a_msg, "hi!!")
    edit = h.tg.sent(B, BOT2, EditMessageText)[-1]
    assert edit.message_id == links[1] and edit.text == "hi!!"
    assert (await h.db.active_chat(A)).sent_a + (await h.db.active_chat(A)).sent_b == 2   # edits don't count


async def test_everything_survives_a_restart(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    chat = await match(h)
    for i in range(10):
        await h.send(BOT1, A, f"a{i}")
        await h.send(BOT2, B, f"b{i}")
    await h.restart()
    after = await h.db.active_chat(B)
    assert after.id == chat.id and after.stage == 1 and (after.sent_a, after.sent_b) == (10, 10)
    h.tg.clear()
    await h.send(BOT3, B, "still here?")               # and from yet another bot
    assert h.tg.sent(A, BOT1, SendMessage)[-1].text == "still here?"


async def test_another_bot_is_used_when_one_is_blocked_and_the_chat_ends_when_none_is_left(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.send(BOT3, A, "/start")                    # A uses BOT3 now
    await h.onboard(BOT2, B, "Bina")
    await h.send(BOT3, A, "/find")
    await h.send(BOT2, B, "/find")
    h.tg.blocked.add((BOT3, A))
    h.tg.clear()
    await h.send(BOT2, B, "hello?")
    assert [b for b, m in h.tg.calls if getattr(m, "chat_id", None) == A] == [BOT3, BOT1]
    h.tg.blocked.add((BOT1, A))
    await h.send(BOT2, B, "anyone?")
    assert await h.db.active_chat(B) is None
    assert "can't be reached" in last_text(h, B)


async def test_next_moves_on_and_does_not_pair_the_same_two_again_straight_away(h):
    for uid, bot_id, name in ((A, BOT1, "Arjun"), (B, BOT2, "Bina"), (C, BOT3, "Chen")):
        await h.onboard(bot_id, uid, name)
    await match(h)
    await h.send(BOT1, A, texts.BTN_NEXT)
    assert any("left the chat" in t for t in h.tg.texts(B))
    assert await h.db.is_searching(A)
    await h.send(BOT2, B, "/find")
    assert await h.db.active_chat(B) is None and await h.db.is_searching(B)
    await h.send(BOT3, C, "/find")                     # A has waited longest
    assert (await h.db.active_chat(C)).has(A)


async def test_dont_match_again_button(h):
    h.app.cfg = replace(h.cfg, rematch_minutes=0)       # only the block keeps them apart
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    chat = await match(h)
    await h.send(BOT2, B, "/stop")
    after = h.tg.sent(B, BOT2, SendMessage)[-2]
    assert buttons(after) == [f"x:b:{chat.id}", f"x:r:{chat.id}"]
    await h.press(BOT2, B, f"x:b:{chat.id}")
    await h.send(BOT1, A, "/find")
    await h.send(BOT2, B, "/find")
    assert await h.db.active_chat(A) is None          # without the block they'd be paired


async def test_report_reaches_admins_and_ban_ends_the_chat(h):
    await h.send(BOT1, ADMIN, "/start")                # admins get reports through a bot they've started
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    await match(h)
    await h.send(BOT1, A, "/report")
    assert "Report #1" in last_text(h, ADMIN)
    assert buttons(h.tg.sent(ADMIN)[-1]) == ["adm:r:1"]
    assert await h.db.active_chat(B) is None
    await h.send(BOT1, ADMIN, f"/ban {B}")
    await h.send(BOT2, B, "/find")
    assert last_text(h, B) == texts.BANNED
    await h.send(BOT1, ADMIN, f"/unban {B}")
    assert (await h.db.get_user(B)).status == "active"


async def test_strangers_cannot_use_admin_commands(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    await h.send(BOT1, A, f"/ban {B}")
    assert (await h.db.get_user(B)).status == "active"


async def test_delete_account_keeps_the_birthday(h):
    await h.onboard(BOT1, A, "Arjun")
    version = (await h.db.get_user(A)).photo_version
    await h.send(BOT1, A, "/delete")
    await h.press(BOT1, A, "del:yes")
    user = await h.db.get_user(A)
    assert (user.status, user.name, user.photo_version, user.dob) == ("new", None, 0, date(2000, 4, 21))
    assert not images.path(h.app.photos, A, version, images.CLEAR).exists()
    await h.send(BOT2, A, "/start")
    await h.press(BOT2, A, "ok:name")
    assert last_text(h, A) == texts.GENDER_ASK        # straight past the birthday


async def test_changing_country_from_the_profile(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.press(BOT1, A, "p:country")
    await h.send(BOT1, A, "BD")
    await h.press(BOT1, A, "c:BD")
    user = await h.db.get_user(A)
    assert (user.status, user.step, user.country) == ("active", None, "BD")


async def test_groups_are_ignored(h):
    h.tg.clear()
    await h.dp.feed_raw_update(h.bots[BOT1], {"update_id": 9999, "message": {
        "message_id": 1, "date": 0, "chat": {"id": -100, "type": "group", "title": "g"},
        "from": {"id": A, "is_bot": False, "first_name": "A"}, "text": "/start"}})
    assert h.tg.calls == [] and await h.db.get_user(A) is None


# ---- who is matched first ----------------------------------------------------------------------

async def seen(h, uid, minutes_ago):
    from datetime import datetime, timedelta, timezone
    from bot.db import now_iso
    at = now_iso(datetime.now(timezone.utc) - timedelta(minutes=minutes_ago))
    await h.db._c.execute("UPDATE user_bots SET seen_at = ? WHERE user_id = ?", (at, uid))


async def two_waiting(h):
    """A then B searching, kept apart by a block so both stay in the queue; C searches last."""
    for uid, bot_id, name in ((A, BOT1, "Arjun"), (B, BOT2, "Bina"), (C, BOT3, "Chen")):
        await h.onboard(bot_id, uid, name)
    await h.db.block(A, B)
    await h.send(BOT1, A, "/find")
    await h.send(BOT2, B, "/find")
    assert await h.db.is_searching(A) and await h.db.is_searching(B)


async def partner_of_c(h):
    await h.send(BOT3, C, "/find")
    return (await h.db.active_chat(C)).other(C)


async def test_someone_active_now_goes_before_someone_who_searched_earlier_and_left(h):
    await two_waiting(h)
    await seen(h, A, 25)          # A searched first but hasn't touched any bot for 25 minutes
    await seen(h, B, 1)
    assert await partner_of_c(h) == B


async def test_activity_counts_in_5_minute_groups(h):
    await two_waiting(h)
    await seen(h, A, 12)          # 10-15 minutes ago
    await seen(h, B, 7)           # 5-10 minutes ago: a more recent group
    assert await partner_of_c(h) == B


async def test_within_a_group_the_longest_waiting_goes_first(h):
    await two_waiting(h)
    await seen(h, A, 3)           # both 0-5 minutes ago: A searched first
    await seen(h, B, 1)
    assert await partner_of_c(h) == A


async def test_after_the_window_it_is_first_come_first_served(h):
    await two_waiting(h)
    await seen(h, A, 90)
    await seen(h, B, 30)          # both past 20 minutes: same group
    assert await partner_of_c(h) == A


# ---- pace: quick bursts don't rush the reveal -------------------------------------------------

async def chat_at(h, at):
    """Send A's next message at time `at` (seconds); returns A's counted total."""
    h.step, h.now = 0, at
    await h.send(BOT1, A, "x")
    return (await h.db.active_chat(A)).sent_a


async def test_messages_count_8_seconds_apart_then_4_then_freely(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    await match(h)
    h.tg.clear()
    assert await chat_at(h, 100) == 1            # the first always counts
    assert await chat_at(h, 107) == 1            # 7 s later: delivered, not counted
    assert len(h.tg.sent(B, BOT2, SendMessage)) == 2
    assert await chat_at(h, 108) == 2            # 8 s after the last counted one
    t = 108
    for n in range(3, 11):
        t += 8
        assert await chat_at(h, t) == n
    assert await chat_at(h, t + 3) == 10         # after 10: 4 s
    assert await chat_at(h, t + 4) == 11
    t += 4
    for n in range(12, 21):
        t += 4
        assert await chat_at(h, t) == n
    assert await chat_at(h, t) == 21             # after 20: no gap at all
    assert await chat_at(h, t) == 22


async def test_the_gap_is_per_person(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    await match(h)
    h.step, h.now = 0, 500
    await h.send(BOT1, A, "hi")
    await h.send(BOT2, B, "hi")                  # same moment, other person: counts
    chat = await h.db.active_chat(A)
    assert (chat.sent_a, chat.sent_b) == (1, 1)


async def test_old_databases_get_the_new_columns(tmp_path):
    import aiosqlite
    from bot.db import DB
    path = tmp_path / "old.db"
    async with aiosqlite.connect(path) as conn:            # a chats table from before the change
        await conn.execute("CREATE TABLE chats (id INTEGER PRIMARY KEY AUTOINCREMENT, user_a INTEGER NOT NULL, "
                           "user_b INTEGER NOT NULL, alias_a TEXT NOT NULL, alias_b TEXT NOT NULL, sent_a INTEGER "
                           "NOT NULL DEFAULT 0, sent_b INTEGER NOT NULL DEFAULT 0, stage INTEGER NOT NULL DEFAULT 0, "
                           "started_at TEXT NOT NULL, ended_at TEXT, ended_by INTEGER, end_reason TEXT)")
        await conn.execute("INSERT INTO chats (user_a, user_b, alias_a, alias_b, sent_a, started_at) "
                           "VALUES (1, 2, 'Vega', 'Io', 4, 'x')")
        await conn.commit()
    db = await DB.open(path)
    chat, _ = await db.count_message(1, 1, 10, 20, (8, 4))
    assert chat.sent_a == 5
    await db.close()


# ---- review fixes --------------------------------------------------------------------------------

D = 504


async def queued_apart(h, *users):
    """Onboard these users and have them all searching, kept apart from each other by blocks."""
    bots = (BOT1, BOT2, BOT3)
    for i, uid in enumerate(users):
        await h.onboard(bots[i % 3], uid, f"User{uid}")
    for a in users:
        for b in users:
            if a < b:
                await h.db.block(a, b)
    for i, uid in enumerate(users):
        await h.send(bots[i % 3], uid, "/find")
        assert await h.db.is_searching(uid)


async def test_blocking_every_bot_takes_you_out_of_the_queue(h):
    await queued_apart(h, A)
    await h.block_bot(BOT1, A)
    assert not await h.db.is_searching(A)


async def test_if_every_waiting_person_is_gone_you_really_are_searching(h):
    await queued_apart(h, A, B, D)
    for uid in (A, B, D):                    # all three blocked us without Telegram telling the bots
        for bot_id in (BOT1, BOT2, BOT3):
            h.tg.blocked.add((bot_id, uid))
    await h.onboard(BOT3, C, "Chen")
    await h.send(BOT3, C, "/find")
    assert await h.db.is_searching(C) and last_text(h, C) == texts.SEARCHING
    assert await h.db.active_chat(C) is None
    assert [await h.db.is_searching(u) for u in (A, B, D)] == [False, False, False]


async def test_tapping_find_again_matches_once_the_rematch_wait_is_over(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    chat = await match(h)
    await h.send(BOT1, A, "/stop")
    await h.send(BOT1, A, "/find")
    await h.send(BOT2, B, "/find")                 # just chatted: both left waiting
    assert await h.db.is_searching(A) and await h.db.is_searching(B)
    await h.db._c.execute("UPDATE chats SET ended_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (chat.id,))
    await h.send(BOT2, B, "/find")                 # hours later: tapping again now pairs them
    assert (await h.db.active_chat(B)).has(A)


async def test_tapping_find_again_keeps_your_place_in_the_queue(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.send(BOT1, A, "/find")
    since = lambda: h.db._c.execute("SELECT since FROM queue WHERE user_id = ?", (A,))  # noqa: E731
    first = (await (await since()).fetchone())[0]
    await h.db._c.execute("UPDATE queue SET since = '2000-01-01T00:00:00+00:00'")
    await h.send(BOT1, A, "/find")
    assert (await (await since()).fetchone())[0] == "2000-01-01T00:00:00+00:00" != first
    assert last_text(h, A) == texts.STILL_SEARCHING


async def test_ban_and_unban_can_never_lift_the_age_block(h):
    await h.send(BOT1, ADMIN, "/start")
    await h.send(BOT2, A, "/start")
    await h.press(BOT2, A, "ok:name")
    t = today()
    await h.send(BOT2, A, f"01/01/{t.year - 16}")
    for cmd in (f"/ban {A}", f"/unban {A}"):
        await h.send(BOT1, ADMIN, cmd)
        assert "under 18" in last_text(h, ADMIN)
        assert (await h.db.get_user(A)).status == "underage"


async def test_a_rate_limit_does_not_end_the_chat(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    await match(h)
    h.tg.flooded.add((BOT1, A))
    await h.send(BOT2, B, "hello?")
    assert await h.db.active_chat(B) is not None
    assert last_text(h, B) == texts.NOT_DELIVERED
    h.tg.flooded.clear()
    await h.send(BOT2, B, "hello?")
    assert h.tg.sent(A, BOT1, SendMessage)[-1].text == "hello?"


async def test_a_match_card_that_fails_undoes_the_match(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    await h.send(BOT1, A, "/find")
    h.tg.broken_photos_to.add(A)                  # A's card can't be sent right now
    await h.send(BOT2, B, "/find")
    assert await h.db.active_chat(A) is None and await h.db.active_chat(B) is None
    assert await h.db.is_searching(A) and await h.db.is_searching(B)
    h.tg.broken_photos_to.clear()
    await h.send(BOT2, B, "/find")                # undone, not "chatted": they can still meet
    assert (await h.db.active_chat(B)).has(A)


async def test_changing_photo_while_searching_stops_the_search_and_never_happens_in_a_chat(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    await h.send(BOT1, A, "/find")
    await h.press(BOT1, A, "p:photo")
    assert not await h.db.is_searching(A) and (await h.db.get_user(A)).step == "photo"
    await h.send(BOT1, A, "/cancel")
    await match(h)
    assert not await h.db.start_edit(A, "photo")
    assert (await h.db.get_user(A)).step is None


async def test_the_reveal_skips_someone_who_just_deleted_their_account(h):
    from bot.handlers import stage_up
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    chat = await match(h)
    await h.db._c.execute("UPDATE users SET name = NULL, gender = NULL, status = 'new' WHERE id = ?", (B,))
    h.tg.clear()
    await stage_up(h.app, chat, 2)                # must not crash
    assert h.tg.sent(A, BOT1, SendPhoto) == []
    assert len(h.tg.sent(B, BOT2, SendPhoto)) == 1


async def test_buttons_on_old_messages_still_work(h):
    await h.onboard(BOT1, A, "Arjun")
    await h.press(BOT1, A, "del:yes", old=True)
    assert (await h.db.get_user(A)).name is None
    assert last_text(h, A) == texts.DELETED
    await h.send(BOT1, A, "/start")
    await h.press(BOT1, A, "ok:name", old=True)
    assert last_text(h, A) == texts.GENDER_ASK
