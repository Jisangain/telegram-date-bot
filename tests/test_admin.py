from aiogram.methods import SendMessage, SendPhoto

from bot import texts
from bot.models import today
from tests.conftest import ADMIN, BOT1, BOT2, BOT3

A, B, C = 501, 502, 503


def buttons(method):
    return [b.callback_data for row in method.reply_markup.inline_keyboard for b in row] if method.reply_markup else []


async def reported_pair(h):
    """A and B chat, A reports B. Returns the report id."""
    await h.send(BOT1, ADMIN, "/start")
    await h.onboard(BOT1, A, "Arjun")
    await h.onboard(BOT2, B, "Bina")
    await h.send(BOT1, A, "/find")
    await h.send(BOT2, B, "/find")
    await h.send(BOT1, A, "/report")
    return 1


async def test_admin_menu_opens_only_for_admins(h):
    await h.send(BOT1, ADMIN, "/admin")
    menu = h.tg.sent(ADMIN)[-1]
    assert "Admin" in menu.text and "adm:n:0" in buttons(menu)
    await h.onboard(BOT2, A, "Arjun")
    h.tg.clear()
    await h.send(BOT2, A, "/admin")
    assert not any("Admin" in t for t in h.tg.texts(A))


async def test_strangers_cannot_press_admin_buttons(h):
    await reported_pair(h)
    await h.press(BOT1, A, f"adm:ban:{B}:1")
    assert (await h.db.get_user(B)).status == "active"
    assert (await h.db.get_report(1))["resolved_at"] is None


async def test_review_and_ban_from_a_report(h):
    await reported_pair(h)
    await h.press(BOT1, ADMIN, "adm:r:1")
    card = h.tg.sent(ADMIN, kind=SendPhoto)[-1]
    assert "Report #1" in card.caption and "Bina" in card.caption and f"<code>{B}</code>" in card.caption
    assert "1 open / 1 total" in card.caption
    assert f"adm:ban:{B}:1" in buttons(card) and "adm:dis:1" in buttons(card)
    await h.press(BOT1, ADMIN, f"adm:ban:{B}:1")
    assert (await h.db.get_user(B)).status == "banned"
    assert (await h.db.get_report(1))["resolution"] == "banned"
    assert "No more open reports" in h.tg.texts(ADMIN)[-1]
    await h.send(BOT2, B, "hi")
    assert h.tg.texts(B)[-1] == texts.BANNED


async def test_dismissing_a_report_leaves_the_person_alone(h):
    await reported_pair(h)
    await h.press(BOT1, ADMIN, "adm:n:0")                 # the Reports button: first open report
    assert "Report #1" in h.tg.sent(ADMIN, kind=SendPhoto)[-1].caption
    await h.press(BOT1, ADMIN, "adm:dis:1")
    assert (await h.db.get_report(1))["resolution"] == "dismissed"
    assert (await h.db.get_user(B)).status == "active"
    await h.press(BOT1, ADMIN, "adm:n:0")
    assert "No open reports" in h.tg.texts(ADMIN)[-1]


async def test_removing_a_photo_makes_them_add_a_new_one(h):
    await reported_pair(h)
    await h.press(BOT1, ADMIN, f"adm:photo:{B}:0")
    user = await h.db.get_user(B)
    assert (user.photo_version, user.status) == (0, "new")
    assert texts.PHOTO_REMOVED in h.tg.texts(B)
    await h.send(BOT2, B, "/find")
    assert h.tg.texts(B)[-1].startswith(texts.PHOTO_ASK)


async def test_ban_and_remove_photo_together(h):
    await reported_pair(h)
    await h.press(BOT1, ADMIN, f"adm:banp:{B}:1")
    user = await h.db.get_user(B)
    assert (user.status, user.photo_version) == ("banned", 0)


async def test_banned_list_and_unban(h):
    await reported_pair(h)
    await h.send(BOT1, ADMIN, f"/ban {B}")
    await h.press(BOT1, ADMIN, "adm:banned")
    listing = h.tg.sent(ADMIN)[-1]
    assert f"adm:unban:{B}:0" in buttons(listing)
    await h.press(BOT1, ADMIN, f"adm:unban:{B}:0")
    assert (await h.db.get_user(B)).status == "active"


async def test_look_up_a_user(h):
    await h.send(BOT1, ADMIN, "/start")
    await h.onboard(BOT2, A, "Arjun", country="Bangladesh")
    await h.send(BOT1, ADMIN, f"/user {A}")
    card = h.tg.sent(ADMIN, kind=SendPhoto)[-1]
    assert "Arjun" in card.caption and "Bangladesh" in card.caption and "Status: <b>active</b>" in card.caption
    await h.send(BOT1, ADMIN, "/user 999")
    assert h.tg.texts(ADMIN)[-1] == "No such user."


async def test_under_18_accounts_have_no_ban_buttons(h):
    await h.send(BOT1, ADMIN, "/start")
    await h.send(BOT3, C, "/start")
    await h.press(BOT3, C, "ok:name")
    await h.send(BOT3, C, f"01/01/{today().year - 15}")
    await h.send(BOT1, ADMIN, f"/user {C}")
    card = h.tg.sent(ADMIN, kind=SendMessage)[-1]
    assert "underage" in card.text and not any(b.startswith(("adm:ban", "adm:unban")) for b in buttons(card))


async def test_stats_show_open_reports(h):
    await reported_pair(h)
    await h.press(BOT1, ADMIN, "adm:stats")
    assert "1 open, 1 total" in h.tg.texts(ADMIN)[-1]
