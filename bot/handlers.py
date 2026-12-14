"""What happens when someone writes to any of the bots. Nothing here depends on which bot it
is: all state is in the database, keyed by the person's Telegram ID."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart, Filter
from aiogram.types import (BufferedInputFile, CallbackQuery, Message, MessageEntity, PhotoSize,
                           ReplyKeyboardRemove, ReplyParameters)


from . import admin, countries, images, names, texts
from . import keyboards as kb
from .app import App, DeliveryFailed, FileUnavailable, fetch
from .config import MIN_AGE
from .db import now_iso
from .models import GENDERS, Chat, User, age_on, parse_dob

log = logging.getLogger(__name__)

MAX_RELAY_BYTES = 20 * 1024 * 1024        # bots can't download bigger files
MEDIA_KINDS = ("photo", "video", "animation", "document", "audio", "voice", "video_note", "sticker")
FILE_NAMES = {"photo": "photo.jpg", "video": "video.mp4", "animation": "animation.mp4", "document": "file",
              "audio": "audio.mp3", "voice": "voice.ogg", "video_note": "video_note.mp4"}


class Unsupported(Exception):
    pass


class TooBig(Exception):
    pass


# ---- filters ---------------------------------------------------------------------------------

class InSetup(Filter):
    """Signing up, or changing their photo or country."""

    async def __call__(self, event, user: User) -> bool:
        return user.current_step() is not None


# ---- small helpers ---------------------------------------------------------------------------

def clean_entities(entities: list[MessageEntity] | None) -> list[MessageEntity] | None:
    """Custom emoji can't be sent by bots."""
    if not entities:
        return None
    kept = [e for e in entities if e.type != "custom_emoji"]
    return kept or None


async def drop_buttons(cb: CallbackQuery) -> None:
    """Removes the buttons that were tapped. Telegram sends very old messages as
    InaccessibleMessage, which can't be edited: then the buttons just stay."""
    if isinstance(cb.message, Message):
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except TelegramAPIError:
            pass


async def telegram_birthday(bot: Bot, uid: int) -> date | None:
    """The birthday on the person's Telegram account, if their privacy settings show it to bots
    and it includes the year."""
    try:
        info = await bot.get_chat(uid)
    except TelegramAPIError:
        return None
    b = info.birthdate
    if b and b.year:
        try:
            return date(b.year, b.month, b.day)
        except ValueError:
            return None
    return None


async def profile_photo(bot: Bot, uid: int) -> list[PhotoSize] | None:
    """Their Telegram profile picture in every size, smallest first, if bots may see it."""
    try:
        photos = await bot.get_user_profile_photos(uid, limit=1)
    except TelegramAPIError:
        return None
    return photos.photos[0] if photos.total_count and photos.photos else None


# ---- signing up (and editing photo/country) --------------------------------------------------

async def prompt(app: App, bot: Bot, user: User, tg_name: str) -> None:
    """Ask for whatever comes next."""
    step = user.current_step()
    uid = user.id
    if step == "consent":
        await bot.send_message(uid, texts.welcome(tg_name), reply_markup=kb.approve("ok:name"))
    elif step == "dob":
        born = await telegram_birthday(bot, uid)
        if born is None:
            await bot.send_message(uid, texts.DOB_ASK)
        elif age_on(born) < MIN_AGE:
            await underage(app, bot, uid, born)
        else:
            await bot.send_message(uid, texts.dob_from_telegram(born), reply_markup=kb.approve("ok:dob"))
    elif step == "gender":
        await bot.send_message(uid, texts.GENDER_ASK, reply_markup=kb.genders())
    elif step == "photo":
        has_tg = await profile_photo(bot, uid) is not None
        await bot.send_message(uid, texts.PHOTO_ASK + (texts.PHOTO_ASK_TG if has_tg else texts.PHOTO_ASK_NO_TG),
                               reply_markup=kb.photo_choice() if has_tg else None)
    elif step == "country":
        await bot.send_message(uid, texts.COUNTRY_ASK)


async def underage(app: App, bot: Bot, uid: int, born: date) -> None:
    await app.db.mark_underage(uid, born)
    await bot.send_message(uid, texts.UNDERAGE, reply_markup=ReplyKeyboardRemove())


async def advance(app: App, bot: Bot, user: User, tg_name: str) -> None:
    """After an answer: the next question, or done."""
    if user.status == "active":                      # an edit from the profile
        await app.db.update_user(user.id, step=None)
        await bot.send_message(user.id, texts.SAVED, reply_markup=kb.menu())
        return
    if user.missing_step() is None:
        user = await app.db.update_user(user.id, status="active", step=None)
        await app.send_photo(bot, user.id, user, images.STRONG, caption=texts.all_set(user), reply_markup=kb.menu())
        return
    await prompt(app, bot, user, tg_name)


async def take_photo(app: App, bot: Bot, user: User, sizes: list[PhotoSize], tg_name: str) -> None:
    await bot.send_message(user.id, texts.PHOTO_CHECKING)
    try:
        user = await app.set_photo(bot, user, sizes)
    except FileUnavailable:
        await bot.send_message(user.id, texts.PHOTO_UNAVAILABLE)
        return
    except images.BadImage:
        await bot.send_message(user.id, texts.PHOTO_BAD)
        return
    await app.send_photo(bot, user.id, user, images.STRONG, caption=texts.PHOTO_PREVIEW)
    await advance(app, bot, user, tg_name)


async def on_setup_message(message: Message, bot: Bot, user: User, app: App) -> None:
    step = user.current_step()
    text = message.text
    tg_name = message.from_user.full_name
    if user.status == "active" and text in ("/cancel", "/stop", texts.BTN_CANCEL):
        await app.db.update_user(user.id, step=None)
        await message.answer(texts.EDIT_CANCELLED, reply_markup=kb.menu())
        return
    if step == "dob" and text and not text.startswith("/"):
        if await telegram_birthday(bot, user.id):
            await message.answer(texts.DOB_USE_TELEGRAM)
            await prompt(app, bot, user, tg_name)
            return
        born = parse_dob(text)
        if born is None or age_on(born) > 100:
            await message.answer(texts.DOB_BAD)
        elif age_on(born) < MIN_AGE:
            await underage(app, bot, user.id, born)
        else:
            user = await app.db.update_user(user.id, dob=born)
            await advance(app, bot, user, tg_name)
        return
    if step == "photo":
        if message.photo:
            await take_photo(app, bot, user, message.photo, tg_name)
            return
        if message.document and (message.document.mime_type or "").startswith("image/"):
            await message.answer(texts.PHOTO_AS_FILE)
            return
    if step == "country":
        if message.location:
            await take_location(message, bot, user, app)
            return
        if text and not text.startswith("/"):
            codes = countries.lookup(text)
            if codes:
                await message.answer(texts.COUNTRY_PICK, reply_markup=kb.country_choice(codes))
            else:
                await message.answer(texts.COUNTRY_UNKNOWN)
            return
    await prompt(app, bot, user, tg_name)


async def take_location(message: Message, bot: Bot, user: User, app: App) -> None:
    loc = message.location
    if not loc.live_period or message.forward_origin:
        await message.answer(texts.LOCATION_STATIC)
        return
    code = await asyncio.to_thread(countries.from_coordinates, loc.latitude, loc.longitude)
    if code is None:
        await message.answer(texts.LOCATION_NOWHERE)
        return
    user = await app.db.update_user(user.id, country=code, country_verified=True)
    await message.answer(texts.location_ok(code))
    await advance(app, bot, user, message.from_user.full_name)


async def expired(cb: CallbackQuery) -> None:
    await cb.answer(texts.EXPIRED)
    await drop_buttons(cb)


async def on_approve_name(cb: CallbackQuery, bot: Bot, user: User, app: App) -> None:
    if user.current_step() != "consent":
        return await expired(cb)
    user = await app.db.update_user(user.id, name=cb.from_user.full_name[:64])
    await cb.answer()
    await drop_buttons(cb)
    await advance(app, bot, user, cb.from_user.full_name)


async def on_approve_dob(cb: CallbackQuery, bot: Bot, user: User, app: App) -> None:
    if user.current_step() != "dob":
        return await expired(cb)
    await cb.answer()
    await drop_buttons(cb)
    born = await telegram_birthday(bot, user.id)     # read again: never trust the old button
    if born is None:
        await prompt(app, bot, user, cb.from_user.full_name)
    elif age_on(born) < MIN_AGE:
        await underage(app, bot, user.id, born)
    else:
        user = await app.db.update_user(user.id, dob=born)
        await advance(app, bot, user, cb.from_user.full_name)


async def on_gender(cb: CallbackQuery, bot: Bot, user: User, app: App) -> None:
    code = cb.data.split(":", 1)[1]
    if user.current_step() != "gender" or code not in GENDERS:
        return await expired(cb)
    user = await app.db.update_user(user.id, gender=code)
    await cb.answer()
    await drop_buttons(cb)
    await advance(app, bot, user, cb.from_user.full_name)


async def on_use_profile_photo(cb: CallbackQuery, bot: Bot, user: User, app: App) -> None:
    if user.current_step() != "photo":
        return await expired(cb)
    await cb.answer()
    await drop_buttons(cb)
    sizes = await profile_photo(bot, user.id)
    if sizes is None:
        await bot.send_message(user.id, texts.PHOTO_NONE)
        return
    await take_photo(app, bot, user, sizes, cb.from_user.full_name)


async def on_country(cb: CallbackQuery, bot: Bot, user: User, app: App) -> None:
    code = cb.data.split(":", 1)[1]
    if user.current_step() != "country":
        return await expired(cb)
    await cb.answer()
    await drop_buttons(cb)
    if code == "no" or countries.name(code) is None:
        await bot.send_message(user.id, texts.COUNTRY_RETYPE)
        return
    user = await app.db.update_user(user.id, country=code, country_verified=False)
    await advance(app, bot, user, cb.from_user.full_name)


# ---- always available ------------------------------------------------------------------------

async def on_start(message: Message, bot: Bot, user: User, app: App) -> None:
    if user.current_step() is not None:
        await prompt(app, bot, user, message.from_user.full_name)
    elif await app.db.active_chat(user.id):
        await message.answer(texts.IN_CHAT, reply_markup=kb.in_chat())
    elif await app.db.is_searching(user.id):
        await message.answer(texts.STILL_SEARCHING, reply_markup=kb.searching())
    else:
        await message.answer(texts.FIND_AGAIN, reply_markup=kb.menu())


async def on_help(message: Message, app: App) -> None:
    await message.answer(texts.help_text(app.usernames, app.cfg.blur_unlock, app.cfg.reveal_unlock))


async def on_privacy(message: Message) -> None:
    await message.answer(texts.PRIVACY)


async def on_delete(message: Message, user: User) -> None:
    await message.answer(texts.DELETE_CONFIRM, reply_markup=kb.confirm_delete())


async def on_delete_answer(cb: CallbackQuery, bot: Bot, user: User, app: App) -> None:
    if cb.data != "del:yes":
        await cb.answer()
        await drop_buttons(cb)
        await bot.send_message(user.id, texts.EDIT_CANCELLED)
        return
    chat = await app.db.delete_account(user.id)
    images.remove_all(app.photos, user.id)
    await cb.answer()
    await drop_buttons(cb)
    if chat:
        await tell_left(app, chat, user.id)
    await bot.send_message(user.id, texts.DELETED, reply_markup=ReplyKeyboardRemove())


# ---- profile ---------------------------------------------------------------------------------

async def on_profile(message: Message, bot: Bot, user: User, app: App) -> None:
    await app.send_photo(bot, user.id, user, images.CLEAR,
                         caption=texts.own_profile(user, app.cfg.blur_unlock, app.cfg.reveal_unlock),
                         reply_markup=kb.profile())


async def on_profile_action(cb: CallbackQuery, bot: Bot, user: User, app: App) -> None:
    action = cb.data.split(":", 1)[1]
    if user.status != "active":
        return await expired(cb)
    if action == "delete":
        await cb.answer()
        await bot.send_message(user.id, texts.DELETE_CONFIRM, reply_markup=kb.confirm_delete())
        return
    if await app.db.active_chat(user.id):
        await cb.answer(texts.FINISH_CHAT_FIRST, show_alert=True)
        return
    await cb.answer()
    if action == "name":
        name = cb.from_user.full_name[:64]
        await app.db.update_user(user.id, name=name)
        await bot.send_message(user.id, texts.name_updated(name))
    elif action in ("photo", "country"):
        if not await app.db.start_edit(user.id, action):
            await bot.send_message(user.id, texts.FINISH_CHAT_FIRST)
            return
        user = await app.db.get_user(user.id)
        await prompt(app, bot, user, cb.from_user.full_name)
        await bot.send_message(user.id, "/cancel to keep the current one.", reply_markup=ReplyKeyboardRemove())


# ---- finding someone -------------------------------------------------------------------------

async def connect(app: App, uid: int, tries: int = 3) -> None:
    """Pair uid with someone waiting, or queue them. Tells everyone involved."""
    now = datetime.now(timezone.utc)
    step, window = app.cfg.active_step_minutes, app.cfg.active_minutes
    result = await app.db.search(
        uid, queue_cutoff=now_iso(now - timedelta(hours=app.cfg.queue_hours)),
        rematch_cutoff=now_iso(now - timedelta(minutes=app.cfg.rematch_minutes)), aliases=names.pick_two(),
        active_cutoffs=[now_iso(now - timedelta(minutes=m)) for m in range(step, window + 1, step)])
    for gone in result.expired:
        await app.tell(gone, texts.search_expired(app.cfg.queue_hours), reply_markup=kb.menu())
    if result.outcome == "in_chat":
        await app.tell(uid, texts.IN_CHAT, reply_markup=kb.in_chat())
    elif result.outcome == "waiting":
        await app.tell(uid, texts.STILL_SEARCHING, reply_markup=kb.searching())
    elif result.outcome == "queued":
        await app.tell(uid, texts.SEARCHING, reply_markup=kb.searching())
    else:
        chat = result.chat
        waiting, me = chat.user_a, chat.user_b
        reached = await send_card(app, chat, viewer=waiting)
        if reached is not True:
            # the match never started: undo it. Someone just briefly unreachable keeps their place;
            # someone who blocked every bot (or left) is dropped
            back = {waiting: result.partner_since} if reached is None and result.partner_since else {}
            await app.db.cancel_match(chat.id, requeue=back)
            if tries > 1:
                await connect(app, uid, tries - 1)    # try the next person
            elif await app.db.enqueue(uid):
                await app.tell(uid, texts.SEARCHING, reply_markup=kb.searching())
            return
        if await send_card(app, chat, viewer=me) is not True:
            if await app.db.end_chat(chat.id, None, "unreachable"):
                await app.tell(waiting, texts.partner_gone(chat.alias(me)), reply_markup=kb.menu())
                await app.db.enqueue(waiting)      # they were searching: keep them searching
                await app.tell(waiting, texts.SEARCHING, reply_markup=kb.searching())


async def send_card(app: App, chat: Chat, viewer: int) -> bool | None:
    """The other person's card, to viewer. True if delivered, False if viewer can't be reached
    or the other person is gone, None if Telegram failed for now."""
    other = await app.db.get_user(chat.other(viewer))
    if not complete(other):
        return False
    caption = texts.match_card(chat.alias(other.id), other, app.cfg.blur_unlock, app.cfg.reveal_unlock,
                               (app.cfg.gap_first, app.cfg.gap_second))
    try:
        return await app.deliver(viewer, lambda b: app.send_photo(
            b, viewer, other, images.STRONG, caption=caption, reply_markup=kb.in_chat(),
            protect_content=True)) is not None
    except (DeliveryFailed, TelegramAPIError, OSError):
        log.exception("couldn't send a match card to user %s", viewer)
        return None


def complete(u: User | None) -> bool:
    """Has a full, active profile (not deleted or banned in the meantime)."""
    return u is not None and u.status == "active" and u.missing_step() is None


async def on_find(message: Message, user: User, app: App) -> None:
    await connect(app, user.id)


async def tell_left(app: App, chat: Chat, leaver: int, gone: bool = False) -> None:
    other = chat.other(leaver)
    text = texts.partner_gone(chat.alias(leaver)) if gone else texts.partner_left(chat.alias(leaver))
    if await app.tell(other, text, reply_markup=kb.after_chat(chat.id)):
        await app.tell(other, texts.FIND_AGAIN, reply_markup=kb.menu())


async def end_current(app: App, user: User, reason: str) -> Chat | None:
    """Ends the person's chat, if they're in one, and tells the other person."""
    chat = await app.db.active_chat(user.id)
    if chat and await app.db.end_chat(chat.id, user.id, reason):
        await tell_left(app, chat, user.id)
        return chat
    return None


async def on_stop(message: Message, user: User, app: App) -> None:
    if await app.db.cancel_search(user.id):
        await message.answer(texts.SEARCH_CANCELLED, reply_markup=kb.menu())
        return
    chat = await end_current(app, user, "stop")
    if chat:
        await message.answer(texts.CHAT_ENDED, reply_markup=kb.after_chat(chat.id))
        await message.answer(texts.FIND_AGAIN, reply_markup=kb.menu())
    else:
        await message.answer(texts.NOT_IN_CHAT, reply_markup=kb.menu())


async def on_next(message: Message, user: User, app: App) -> None:
    chat = await end_current(app, user, "next")
    if chat:
        await message.answer(texts.CHAT_ENDED, reply_markup=kb.after_chat(chat.id))
    await connect(app, user.id)


async def on_report_command(message: Message, user: User, app: App) -> None:
    chat = await app.db.active_chat(user.id)
    if chat is None:
        await message.answer(texts.REPORT_HOW)
        return
    if await app.db.end_chat(chat.id, user.id, "report"):
        await tell_left(app, chat, user.id)
    await file_report(app, chat, user.id)
    await message.answer(texts.reported(chat.alias(chat.other(user.id))), reply_markup=kb.menu())


async def file_report(app: App, chat: Chat, reporter: int) -> None:
    reported = chat.other(reporter)
    report_id = await app.db.report(chat.id, reporter, reported)
    await app.notify_admins(texts.admin_report(report_id, reporter, reported, chat.id),
                            reply_markup=admin._kb([("🔍 Review", f"adm:r:{report_id}")]))


async def on_after_chat(cb: CallbackQuery, bot: Bot, user: User, app: App) -> None:
    _, kind, chat_id = cb.data.split(":")
    chat = await app.db.get_chat(int(chat_id))
    if chat is None or not chat.has(user.id) or chat.ended_at is None:
        return await expired(cb)
    alias = chat.alias(chat.other(user.id))
    if kind == "r":
        await file_report(app, chat, user.id)
        text = texts.reported(alias)
    else:
        await app.db.block(user.id, chat.other(user.id))
        text = texts.blocked(alias)
    await cb.answer()
    try:
        if not isinstance(cb.message, Message):
            raise TypeError
        await cb.message.edit_text(text, reply_markup=None)
    except (TelegramAPIError, TypeError):
        await bot.send_message(user.id, text)


# ---- chatting --------------------------------------------------------------------------------

async def pass_on(src: Bot, dst: Bot, chat_id: int, m: Message, reply: ReplyParameters | None, protect: bool):
    """Sends message m (received by bot src) to chat_id through bot dst. Within one bot it's a
    plain copy. Across bots the file is downloaded and uploaded again, because a Telegram file ID
    only works in the bot that received it."""
    if m.text is not None:
        return await dst.send_message(chat_id, m.text, entities=clean_entities(m.entities), parse_mode=None,
                                      reply_parameters=reply, protect_content=protect)
    if m.location and not m.venue and not m.location.live_period:
        return await dst.send_location(chat_id, m.location.latitude, m.location.longitude, reply_parameters=reply)
    kind = next((k for k in MEDIA_KINDS if getattr(m, k)), None)
    if kind is None:
        raise Unsupported
    if src.id == dst.id:
        return await dst.copy_message(chat_id, m.chat.id, m.message_id, reply_parameters=reply)
    item = m.photo[-1] if kind == "photo" else getattr(m, kind)
    if (item.file_size or 0) > MAX_RELAY_BYTES:
        raise TooBig
    data = await fetch(src, item.file_id, item.file_id)
    if kind == "sticker":
        filename = "sticker.tgs" if item.is_animated else "sticker.webm" if item.is_video else "sticker.webp"
        return await dst.send_sticker(chat_id, BufferedInputFile(data, filename), reply_parameters=reply)
    file = BufferedInputFile(data, getattr(item, "file_name", None) or FILE_NAMES[kind])
    if kind == "video_note":
        return await dst.send_video_note(chat_id, file, reply_parameters=reply)
    caption = {"caption": m.caption, "caption_entities": clean_entities(m.caption_entities), "parse_mode": None}
    send = {"photo": dst.send_photo, "video": dst.send_video, "animation": dst.send_animation,
            "document": dst.send_document, "audio": dst.send_audio, "voice": dst.send_voice}[kind]
    return await send(chat_id, file, **caption, reply_parameters=reply)


async def on_chat_message(message: Message, bot: Bot, user: User, app: App) -> None:
    chat = await app.db.active_chat(user.id)
    if chat is None:
        if await app.db.is_searching(user.id):
            await message.answer(texts.STILL_SEARCHING, reply_markup=kb.searching())
        else:
            await message.answer(texts.NOT_IN_CHAT, reply_markup=kb.menu())
        return
    if message.text is not None and message.text.startswith("/"):
        await message.answer(texts.UNKNOWN_COMMAND)
        return
    peer = chat.other(user.id)
    if message.text is None and chat.stage < 2:
        await message.answer(texts.media_locked(chat.sent(user.id), chat.sent(peer), app.cfg.reveal_unlock))
        return
    link = None
    if message.reply_to_message:
        link = await app.db.peer_message(user.id, bot.id, message.reply_to_message.message_id)

    async def send(dst: Bot):
        reply = (ReplyParameters(message_id=link[1], allow_sending_without_reply=True)
                 if link and link[0] == dst.id else None)
        return await pass_on(bot, dst, peer, message, reply, protect=chat.stage < 2)

    try:
        result = await app.deliver(peer, send)
    except Unsupported:
        await message.answer(texts.UNSUPPORTED)
        return
    except TooBig:
        await message.answer(texts.TOO_BIG)
        return
    except (DeliveryFailed, FileUnavailable):
        await message.answer(texts.NOT_DELIVERED)
        return
    if result is None:                                   # they blocked every one of our bots
        if await app.db.end_chat(chat.id, peer, "unreachable"):
            await message.answer(texts.partner_gone(chat.alias(peer)), reply_markup=kb.menu())
        return
    dst, sent = result
    await app.db.link(chat.id, user.id, bot.id, message.message_id, peer, dst.id, sent.message_id)
    if message.text is not None:
        chat, stage = await app.db.count_message(chat.id, user.id, app.cfg.blur_unlock, app.cfg.reveal_unlock,
                                                 (app.cfg.gap_first, app.cfg.gap_second))
        if stage:
            await stage_up(app, chat, stage)


async def stage_up(app: App, chat: Chat, stage: int) -> None:
    """Each person gets the other's photo again: less blurred, or clear with their name."""
    for viewer in (chat.user_a, chat.user_b):
        other = await app.db.get_user(chat.other(viewer))
        if not complete(other):
            continue                                     # deleted or banned a moment ago
        alias = chat.alias(other.id)
        if stage >= 2:
            level, caption = images.CLEAR, texts.revealed(alias, other)
        else:
            level, caption = images.LIGHT, texts.blur_lower(alias, app.cfg.reveal_unlock)

        async def send(b: Bot, viewer=viewer, other=other, level=level, caption=caption):
            return await app.send_photo(b, viewer, other, level, caption=caption, protect_content=stage < 2)

        try:
            await app.deliver(viewer, send)
        except (DeliveryFailed, TelegramAPIError, OSError):
            log.exception("couldn't send the stage %s photo to user %s", stage, viewer)


async def on_edited(message: Message, user: User, app: App, bot: Bot) -> None:
    if message.text is None and message.caption is None:
        return                                           # e.g. live location updates
    chat = await app.db.active_chat(user.id)
    link = chat and await app.db.peer_message(user.id, bot.id, message.message_id)
    dst = link and app.bots.get(link[0])
    if not dst:
        return
    peer = chat.other(user.id)
    try:
        if message.text is not None:
            await dst.edit_message_text(chat_id=peer, message_id=link[1], text=message.text,
                                        entities=clean_entities(message.entities), parse_mode=None)
        else:
            await dst.edit_message_caption(chat_id=peer, message_id=link[1], caption=message.caption,
                                           caption_entities=clean_entities(message.caption_entities), parse_mode=None)
    except TelegramAPIError:
        pass


# ---- wiring ----------------------------------------------------------------------------------

def make_router() -> Router:
    r = Router()
    admin.register(r)

    r.message.register(on_start, CommandStart())
    r.message.register(on_help, Command("help"))
    r.message.register(on_help, F.text == texts.BTN_HELP)
    r.message.register(on_privacy, Command("privacy"))
    r.message.register(on_delete, Command("delete"))
    r.callback_query.register(on_delete_answer, F.data.startswith("del:"))

    r.callback_query.register(on_approve_name, F.data == "ok:name")
    r.callback_query.register(on_approve_dob, F.data == "ok:dob")
    r.callback_query.register(on_gender, F.data.startswith("g:"))
    r.callback_query.register(on_use_profile_photo, F.data == "ph:tg")
    r.callback_query.register(on_country, F.data.startswith("c:"))
    r.message.register(on_setup_message, InSetup())

    r.message.register(on_find, Command("find"))
    r.message.register(on_find, F.text == texts.BTN_FIND)
    r.message.register(on_next, Command("next"))
    r.message.register(on_next, F.text == texts.BTN_NEXT)
    r.message.register(on_stop, Command("stop", "cancel"))
    r.message.register(on_stop, F.text.in_({texts.BTN_STOP, texts.BTN_CANCEL}))
    r.message.register(on_report_command, Command("report"))
    r.message.register(on_profile, Command("profile"))
    r.message.register(on_profile, F.text == texts.BTN_PROFILE)
    r.callback_query.register(on_profile_action, F.data.startswith("p:"))
    r.callback_query.register(on_after_chat, F.data.startswith("x:"))

    r.message.register(on_chat_message)
    r.edited_message.register(on_edited)
    r.callback_query.register(expired)
    return r
