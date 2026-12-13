from aiogram.types import InlineKeyboardButton as IB
from aiogram.types import InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from . import countries, texts
from .models import GENDERS


def _reply(rows) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t) for t in row] for row in rows],
                               resize_keyboard=True, is_persistent=True)


def menu() -> ReplyKeyboardMarkup:
    return _reply([[texts.BTN_FIND], [texts.BTN_PROFILE, texts.BTN_HELP]])


def searching() -> ReplyKeyboardMarkup:
    return _reply([[texts.BTN_CANCEL]])


def in_chat() -> ReplyKeyboardMarkup:
    return _reply([[texts.BTN_NEXT, texts.BTN_STOP]])


def approve(data: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[IB(text="✅ I approve", callback_data=data)]])


def genders() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[IB(text=f"{e} {label}", callback_data=f"g:{code}")
                                                  for code, (e, label) in GENDERS.items()]])


def photo_choice() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[IB(text="🖼 Use my profile picture", callback_data="ph:tg")]])


def country_choice(codes: list[str]) -> InlineKeyboardMarkup:
    rows = [[IB(text=countries.label(c), callback_data=f"c:{c}")] for c in codes]
    rows.append([IB(text="✖️ None of these", callback_data="c:no")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def profile() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [IB(text="🖼 Change photo", callback_data="p:photo"), IB(text="🌍 Change country", callback_data="p:country")],
        [IB(text="✏️ Update name from Telegram", callback_data="p:name")],
        [IB(text="🗑 Delete account", callback_data="p:delete")],
    ])


def confirm_delete() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[IB(text="🗑 Yes, delete", callback_data="del:yes"),
                                                  IB(text="Keep it", callback_data="del:no")]])


def after_chat(chat_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[IB(text="🚫 Don't match again", callback_data=f"x:b:{chat_id}"),
                                                  IB(text="🚩 Report", callback_data=f"x:r:{chat_id}")]])
