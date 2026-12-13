"""Admin menu inside the bots, for the Telegram IDs in ADMIN_IDS only.

/admin opens it: stats, open reports one at a time (with the reported person's card and Ban /
Dismiss / Ban + remove photo), banned users, and looking anyone up with /user <id>. Message
content is never available: the bots don't store it."""
from __future__ import annotations

import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, Filter
from aiogram.types import CallbackQuery
from aiogram.types import InlineKeyboardButton as IB
from aiogram.types import InlineKeyboardMarkup, Message

from . import countries, images, texts
from .app import App
from .models import GENDERS, User

log = logging.getLogger(__name__)


class IsAdmin(Filter):
    async def __call__(self, event, app: App) -> bool:
        return event.from_user is not None and event.from_user.id in app.cfg.admin_ids


def _kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[IB(text=t, callback_data=d) for t, d in row] for row in rows if row])


def menu_kb(open_reports: int) -> InlineKeyboardMarkup:
    return _kb([("📊 Stats", "adm:stats"), (f"🚩 Reports ({open_reports})", "adm:n:0")],
               [("🚫 Banned", "adm:banned"), ("🔎 Look up a user", "adm:find")])


def user_kb(u: User, report_id: int | None = None) -> InlineKeyboardMarkup:
    r = report_id or 0
    rows = []
    if u.status == "banned":
        rows.append([("✅ Unban", f"adm:unban:{u.id}:{r}")])
    elif u.status != "underage":
        rows.append([("⛔ Ban", f"adm:ban:{u.id}:{r}"), ("⛔ Ban + remove photo", f"adm:banp:{u.id}:{r}")])
        if u.photo_version:
            rows.append([("🖼 Remove photo only", f"adm:photo:{u.id}:{r}")])
    if report_id:
        rows.append([("👌 Dismiss report", f"adm:dis:{report_id}"), ("⏭ Next report", f"adm:n:{report_id}")])
    rows.append([("☰ Menu", "adm:menu")])
    return _kb(*rows)


def user_card(u: User, s: dict) -> str:
    lines = [f"<b>{escape(u.name or 'no name')}</b> · <code>{u.id}</code>", f"Status: <b>{u.status}</b>"
             + (" · in a chat" if s["in_chat"] else " · searching" if s["searching"] else "")]
    if u.gender and u.dob:
        lines.append(f"{GENDERS[u.gender][0]} {GENDERS[u.gender][1]} · {u.age}")
    elif u.dob:
        lines.append(f"Age {u.age}")
    if u.country:
        lines.append(f"{countries.label(u.country)} · " + ("verified" if u.country_verified else "unverified"))
    lines.append(f"Chats: {s['chats']} · reports against: {s['reports_open']} open / {s['reports_total']} total"
                 f" · reports made: {s['reports_made']}")
    lines.append(f"Joined {(s['joined'] or '')[:10]} · last seen {(s['last_seen'] or 'never')[:16].replace('T', ' ')}"
                 f" UTC · bots: {s['bots']}")
    return "\n".join(lines)


def report_header(r) -> str:
    state = "open" if r["resolved_at"] is None else f"{r['resolution']}"
    return (f"🚩 <b>Report #{r['id']}</b> ({state}) · {r['created_at'][:16].replace('T', ' ')} UTC\n"
            f"<code>{r['reporter']}</code> reported this person (chat {r['chat_id']}).\n\n")


async def show_user(app: App, bot: Bot, admin: int, uid: int, report=None) -> None:
    u = await app.db.get_user(uid)
    if u is None:
        await bot.send_message(admin, "No such user.")
        return
    caption = (report_header(report) if report else "") + user_card(u, await app.db.user_summary(uid))
    kb = user_kb(u, report["id"] if report and report["resolved_at"] is None else None)
    if u.photo_version:
        await app.send_photo(bot, admin, u, images.CLEAR, caption=caption, reply_markup=kb)
    else:
        await bot.send_message(admin, caption + "\n(no photo)", reply_markup=kb)


async def show_menu(app: App, bot: Bot, admin: int) -> None:
    s = await app.db.stats()
    await bot.send_message(admin, "🛠 <b>Admin</b>", reply_markup=menu_kb(s["open_reports"]))


# ---- handlers -----------------------------------------------------------------------------------

async def on_admin(message: Message, bot: Bot, app: App) -> None:
    await show_menu(app, bot, message.from_user.id)


async def on_stats(message: Message, app: App) -> None:
    await message.answer(texts.stats(await app.db.stats()), reply_markup=_kb([("🔄 Refresh", "adm:stats")]))


async def on_user(message: Message, bot: Bot, app: App) -> None:
    arg = (message.text or "").partition(" ")[2].strip()
    if not arg.isdigit():
        await message.answer("Send <code>/user 123456789</code> with the person's Telegram ID "
                             "(it's in every report).")
        return
    await show_user(app, bot, message.from_user.id, int(arg))


async def on_ban_command(message: Message, bot: Bot, app: App) -> None:
    cmd, _, arg = (message.text or "").partition(" ")
    if not arg.strip().isdigit():
        await message.answer(f"Usage: {cmd} <user id>")
        return
    await message.answer(await set_ban(app, message.from_user.id, int(arg), cmd.startswith("/ban")))


async def set_ban(app: App, admin: int, uid: int, ban: bool, remove_photo: bool = False) -> str:
    """Bans or unbans; returns what happened, for the admin."""
    from .handlers import tell_left

    target = await app.db.get_user(uid)
    if target is None:
        return "No such user."
    if target.status == "underage":
        return f"{uid} is blocked for being under 18. That can't be changed."
    if not ban:
        await app.db.set_status(uid, "active" if target.missing_step() is None else "new")
        return f"✅ Unbanned {uid}."
    chat = await app.db.set_status(uid, "banned")
    if chat:
        await tell_left(app, chat, uid)
    if remove_photo:
        await app.db.remove_photo(uid)
        images.remove_all(app.photos, uid)
    closed = await app.db.resolve_reports(admin, "banned", reported=uid)
    return f"⛔ Banned {uid}" + (", photo removed" if remove_photo else "") + \
        (f", {closed} report(s) closed." if closed else ".")


async def on_callback(cb: CallbackQuery, bot: Bot, app: App) -> None:
    admin = cb.from_user.id
    parts = cb.data.split(":")
    action = parts[1]
    await cb.answer()
    if action == "menu":
        await show_menu(app, bot, admin)
    elif action == "stats":
        await bot.send_message(admin, texts.stats(await app.db.stats()),
                               reply_markup=_kb([("🔄 Refresh", "adm:stats")], [("☰ Menu", "adm:menu")]))
    elif action == "find":
        await bot.send_message(admin, "Send <code>/user 123456789</code> with the person's Telegram ID.")
    elif action == "banned":
        users = await app.db.banned()
        if not users:
            await bot.send_message(admin, "Nobody is banned.", reply_markup=_kb([("☰ Menu", "adm:menu")]))
        else:
            rows = [[(f"✅ Unban {u.id} {u.name or ''}"[:60], f"adm:unban:{u.id}:0")] for u in users]
            await bot.send_message(admin, f"🚫 <b>Banned</b> (latest {len(users)})",
                                   reply_markup=_kb(*rows, [("☰ Menu", "adm:menu")]))
    elif action == "n":                                     # next open report after this one
        report = await app.db.next_open_report(int(parts[2]))
        if report is None:
            await bot.send_message(admin, "🎉 No open reports.", reply_markup=_kb([("☰ Menu", "adm:menu")]))
        else:
            await show_user(app, bot, admin, report["reported"], report)
    elif action == "r":                                     # a specific report
        report = await app.db.get_report(int(parts[2]))
        if report:
            await show_user(app, bot, admin, report["reported"], report)
    elif action == "dis":
        report_id = int(parts[2])
        await app.db.resolve_reports(admin, "dismissed", report_id=report_id)
        await done(cb, f"👌 Report #{report_id} dismissed.")
        await on_next(cb, bot, app, report_id)
    elif action in ("ban", "banp", "unban", "photo"):
        uid, report_id = int(parts[2]), int(parts[3])
        if action == "photo":
            from .handlers import tell_left
            chat = await app.db.remove_photo(uid)
            images.remove_all(app.photos, uid)
            if chat:
                await tell_left(app, chat, uid)
            await app.tell(uid, texts.PHOTO_REMOVED)
            result = f"🖼 Photo of {uid} removed. They have to add a new one before they can match."
        else:
            result = await set_ban(app, admin, uid, action != "unban", remove_photo=action == "banp")
        await done(cb, result)
        if report_id and action != "unban":
            await on_next(cb, bot, app, report_id)


async def on_next(cb: CallbackQuery, bot: Bot, app: App, after: int) -> None:
    report = await app.db.next_open_report(after)
    if report is not None:
        await show_user(app, bot, cb.from_user.id, report["reported"], report)
    else:
        await bot.send_message(cb.from_user.id, "🎉 No more open reports.", reply_markup=_kb([("☰ Menu", "adm:menu")]))


async def done(cb: CallbackQuery, result: str) -> None:
    """Shows the outcome on the card the button was on (or as a new message)."""
    msg = cb.message
    try:
        if not isinstance(msg, Message):
            raise TypeError
        if msg.photo:
            await msg.edit_caption(caption=f"{msg.html_text}\n\n<b>{result}</b>"[:1024], reply_markup=None)
        else:
            await msg.edit_text(f"{msg.html_text}\n\n<b>{result}</b>", reply_markup=None)
    except (TelegramAPIError, TypeError):
        await cb.bot.send_message(cb.from_user.id, result)


def register(r: Router) -> None:
    r.message.register(on_admin, Command("admin"), IsAdmin())
    r.message.register(on_stats, Command("stats"), IsAdmin())
    r.message.register(on_user, Command("user"), IsAdmin())
    r.message.register(on_ban_command, Command("ban", "unban"), IsAdmin())
    r.callback_query.register(on_callback, F.data.startswith("adm:"), IsAdmin())
