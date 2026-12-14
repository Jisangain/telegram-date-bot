"""Everything the bots say. HTML; anything people typed is escaped."""
from __future__ import annotations

from datetime import date
from html import escape

from . import countries
from .models import GENDERS, User, age_on

BTN_FIND = "🔍 Find someone"
BTN_PROFILE = "👤 My profile"
BTN_HELP = "❓ Help"
BTN_NEXT = "⏭ Next"
BTN_STOP = "⛔ Stop"
BTN_CANCEL = "✖️ Cancel search"


def welcome(tg_name: str) -> str:
    return (
        "👋 <b>Welcome!</b>\n"
        "Meet people from all over the world in anonymous one-to-one chats.\n\n"
        "• You must be <b>18 or older</b>.\n"
        "• A new match sees your gender, age, country and a blurred photo. Only text can be sent.\n"
        "• When you've each sent 10 messages, the blur gets lighter.\n"
        "• At 20 each, you see each other's photo and name, and can send photos and files.\n\n"
        f"This app will use your name: <b>{escape(tg_name)}</b>\n"
        "It stays hidden until that reveal."
    )


def dob_from_telegram(born: date) -> str:
    return (f"🎂 Your Telegram birthday is <b>{born:%d/%m/%Y}</b>, so you're {age_on(born)}.\n\n"
            "Other people only see your age, never the date. It can't be changed later.")


DOB_ASK = ("🎂 Send your birthday as <b>dd/mm/yyyy</b>, for example 21/04/2001.\n\n"
           "Other people only see your age, never the date. It can't be changed later.")
DOB_BAD = "That doesn't look like a real birthday. Use dd/mm/yyyy, for example 21/04/2001."
DOB_USE_TELEGRAM = "Your Telegram account already has a birthday, so we use that one. Tap the button below."
UNDERAGE = "Sorry, you have to be 18 or older to use this app."
BANNED = "Your account has been suspended."
GENDER_ASK = "What's your gender?"
PHOTO_ASK = ("📸 Add a photo of yourself.\n\n"
             "A new match first sees it <b>blurred</b>, so choose one where you're clearly visible: "
             "they should at least be able to tell whether you're a man or a woman.\n\n"
             "Send a photo here")
PHOTO_ASK_TG = " or use your Telegram profile picture."
PHOTO_ASK_NO_TG = (".\n\n<i>Want to use your Telegram profile picture? Bots can't see it with your current "
                   "privacy settings. Set Settings → Privacy and Security → Profile Photos to Everybody, "
                   "then send /start.</i>")
PHOTO_AS_FILE = "Please send it as a photo, not as a file."
PHOTO_BAD = "I couldn't read that photo. Try another one."
PHOTO_CHECKING = "⏳ Checking your photo…"
PHOTO_UNAVAILABLE = "⚠️ Telegram couldn't give me that photo. Please send it again, or try another one."
PHOTO_NONE = "I can't see a Telegram profile picture. Send a photo here instead."
PHOTO_PREVIEW = "👆 This is how a new match sees your photo at first."
COUNTRY_ASK = (
    "🌍 <b>Where are you?</b>\n\n"
    "• <b>Type your country</b>, the full name or a short form like <i>India</i>, <i>IN</i> or <i>USA</i>. "
    "It shows as <i>unverified</i>.\n"
    "• Or share your <b>live location</b> to show ✅ <b>verified</b>: tap 📎 → Location → "
    "<i>Share My Live Location</i>. You can stop sharing straight after.\n\n"
    "We only keep the country, never your location."
)
COUNTRY_PICK = "Which one?"
COUNTRY_UNKNOWN = "I couldn't find that country. Try the full name or its 2-letter code, like IN."
COUNTRY_RETYPE = "OK, type your country again."
LOCATION_STATIC = ("That's a single pin, which can be dropped anywhere on the map, so it can't verify you.\n\n"
                   "Share your <b>live</b> location instead (📎 → Location → <i>Share My Live Location</i>), "
                   "or type your country.")
LOCATION_NOWHERE = "I couldn't tell which country that location is in. Type your country instead."
EXPIRED = "This button has expired."
SAVED = "✅ Saved."
EDIT_CANCELLED = "OK, nothing changed."
FINISH_CHAT_FIRST = "Finish your chat first (/stop)."

SEARCHING = "🔎 Looking for someone… I'll message you as soon as you're matched.\n/stop to cancel."
STILL_SEARCHING = "🔎 Still looking for someone. /stop to cancel."
SEARCH_CANCELLED = "Search cancelled."
NOT_IN_CHAT = "You're not chatting with anyone. Tap 🔍 Find someone."
IN_CHAT = "You're already in a chat. /next for someone new, /stop to end it."
CHAT_ENDED = "Chat ended."
FIND_AGAIN = "Tap 🔍 Find someone to meet someone new."
AFTER_CHAT = "Not a good match?"
UNKNOWN_COMMAND = "I don't know that command. /help lists them."
UNSUPPORTED = "This kind of message can't be sent here."
TOO_BIG = "That file is too big to pass on (the limit is 20 MB)."
PHOTO_REMOVED = ("A moderator removed your photo. Please add a new one of yourself before you search again: "
                 "send /start.")
NOT_DELIVERED = "⚠️ Telegram is busy and that message didn't go through. Please send it again."
FAILED = "⚠️ Something went wrong on our side. Please try that again."
REPORT_HOW = "To report someone, tap 🚩 Report under the message that ended your chat with them."
DELETE_CONFIRM = ("Delete your account?\n\nYour name, photo, gender and country are removed and any chat ends. "
                  "Your birthday is kept, so it can't be changed if you come back.")
DELETED = "Your account is deleted. Send /start if you ever want to come back."


def search_expired(hours: float) -> str:
    return f"Your search stopped after {hours:g} hours without a match. Tap 🔍 Find someone to try again."


def gender_line(u: User) -> str:
    emoji, label = GENDERS[u.gender]
    return f"{emoji} {label} · {u.age}"


def country_line(u: User) -> str:
    return f"{countries.label(u.country)} · " + ("✅ verified" if u.country_verified else "unverified")


def location_ok(code: str) -> str:
    return f"✅ Verified: {countries.label(code)}. You can stop sharing your live location now."


def all_set(u: User) -> str:
    return ("🎉 <b>You're all set!</b> This is how a new match sees you, under a random name:\n\n"
            f"{gender_line(u)}\n{country_line(u)}\n\n"
            "Tap 🔍 Find someone to start. There are no filters: you meet whoever is looking right now.")


def own_profile(u: User, blur_at: int, reveal_at: int) -> str:
    return (f"<b>{escape(u.name)}</b>\n{gender_line(u)}\n{country_line(u)}\n\n"
            f"A match sees this photo heavily blurred at first, less blurred once you've each sent "
            f"{blur_at} messages, and clearly, with your name, at {reveal_at}.")


def pace(blur_at: int, gaps: tuple[float, float]) -> str:
    return (f"Messages count when they're at least {gaps[0]:g} seconds apart ({gaps[1]:g} seconds after "
            f"the first {blur_at}).")


def match_card(alias: str, other: User, blur_at: int, reveal_at: int, gaps: tuple[float, float] = (0, 0)) -> str:
    return (f"💬 You're now chatting with <b>{alias}</b>\n\n{gender_line(other)}\n{country_line(other)}\n\n"
            f"🔒 Name hidden, photo blurred, text only. When you've each sent {blur_at} messages the blur gets "
            f"lighter. At {reveal_at}, you see each other properly and can send photos and files."
            + (f" {pace(blur_at, gaps)}" if any(gaps) else "") + "\n\n/next for someone else · /stop to end")


def blur_lower(alias: str, reveal_at: int) -> str:
    return f"🔓 <b>{alias}</b>, a little clearer. At {reveal_at} messages each, you'll see each other properly."


def revealed(alias: str, other: User) -> str:
    return (f"🎉 <b>{alias}</b> is <b>{escape(other.name)}</b>!\n"
            "You can now send photos, voice messages and files too.")


def media_locked(mine: int, theirs: int, reveal_at: int) -> str:
    return (f"🔒 Only text for now. Photos, stickers, voice and files unlock when you've each sent "
            f"{reveal_at} messages (you {min(mine, reveal_at)}/{reveal_at}, them {min(theirs, reveal_at)}/{reveal_at}).")


def partner_left(alias: str) -> str:
    return f"👋 <b>{alias}</b> left the chat."


def partner_gone(alias: str) -> str:
    return f"<b>{alias}</b> can't be reached any more, so the chat has ended."


def blocked(alias: str) -> str:
    return f"🚫 You won't be matched with {alias} again."


def reported(alias: str) -> str:
    return f"🚩 Thanks. {alias} was reported and you won't be matched again."


def name_updated(name: str) -> str:
    return f"✅ Your name is now <b>{escape(name)}</b>."


def help_text(usernames: list[str], blur_at: int, reveal_at: int) -> str:
    bots = ", ".join(f"@{u}" for u in usernames)
    return (
        "<b>How it works</b>\n"
        "• 🔍 <b>Find someone</b> pairs you with another person who is looking. There are no filters.\n"
        "• At first you see each other's gender, age, country and a blurred photo, under a random name. "
        "Only text can be sent.\n"
        f"• When you've each sent {blur_at} messages, the blur gets lighter.\n"
        f"• At {reveal_at} each, you see each other's photo and name and can send photos, voice and files.\n"
        f"• These bots share one account: {bots}. Start in one, carry on in another.\n\n"
        "<b>Commands</b>\n"
        "/find – meet someone\n"
        "/next – end this chat and find someone new\n"
        "/stop – end the chat, or stop searching\n"
        "/report – end the chat and report the person\n"
        "/profile – your photo, country and name\n"
        "/privacy – what we store\n"
        "/delete – delete your account\n\n"
        "You must be 18 or older. Be kind: people who are reported can be banned."
    )


PRIVACY = (
    "<b>What we store</b>\n"
    "• Your Telegram ID and which of our bots you've started.\n"
    "• The name you approved, your birthday, gender and country, and whether the country was verified. "
    "From a live location we keep only the country, never the location.\n"
    "• Your photo and two blurred copies of it.\n"
    "• For each chat: who was in it, the random names, how many messages each of you sent, and when it "
    "started and ended. We never store what you write or send: it's passed straight on. While a chat is open "
    "we keep message numbers so replies and edits reach the right message; they're deleted when it ends.\n"
    "• Blocks and reports.\n\n"
    "A match sees your age, never your birthday, and your name only after the reveal.\n"
    "/delete removes your name, photo, gender and country. Your Telegram ID and birthday are kept so the "
    "age check can't be bypassed."
)


def stats(s: dict) -> str:
    users = ", ".join(f"{k} {v}" for k, v in sorted(s["users"].items())) or "none"
    return (f"<b>Users</b>: {users}\n<b>Searching</b>: {s['searching']}\n<b>Open chats</b>: {s['open_chats']}\n"
            f"<b>Chats in 24 h</b>: {s['chats_24h']}\n<b>Reports</b>: {s['open_reports']} open, {s['reports']} total")


def admin_report(report_id: int, reporter: int, reported_id: int, chat_id: int) -> str:
    return (f"🚩 Report #{report_id}: <code>{reporter}</code> reported <code>{reported_id}</code> "
            f"(chat {chat_id}).")
