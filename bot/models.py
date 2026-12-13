"""Plain records for rows of the users and chats tables, plus age helpers."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone

# onboarding order; "consent" is approving the use of the Telegram name
STEPS = ("consent", "dob", "gender", "photo", "country")
GENDERS = {"m": ("♂️", "Male"), "f": ("♀️", "Female"), "o": ("⚧️", "Other")}


def today() -> date:
    return datetime.now(timezone.utc).date()


def age_on(born: date, on: date | None = None) -> int:
    on = on or today()
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


_DOB = re.compile(r"^\s*(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{4})\s*$")


def parse_dob(text: str) -> date | None:
    """dd/mm/yyyy (also with - or .). None if it isn't a real, past date."""
    m = _DOB.match(text or "")
    if not m:
        return None
    day, month, year = map(int, m.groups())
    try:
        born = date(year, month, day)
    except ValueError:
        return None
    return born if date(1900, 1, 1) <= born <= today() else None


@dataclass
class User:
    id: int
    status: str                 # new | active | underage | banned
    step: str | None            # set only while an active user edits their photo or country
    name: str | None
    dob: date | None
    gender: str | None
    country: str | None
    country_verified: bool
    photo_version: int          # 0 = no photo yet
    last_bot_id: int | None

    @classmethod
    def from_row(cls, r) -> "User":
        return cls(
            id=r["id"], status=r["status"], step=r["step"], name=r["name"],
            dob=date.fromisoformat(r["dob"]) if r["dob"] else None,
            gender=r["gender"], country=r["country"], country_verified=bool(r["country_verified"]),
            photo_version=r["photo_version"], last_bot_id=r["last_bot_id"],
        )

    def missing_step(self) -> str | None:
        """First onboarding step that still needs an answer."""
        done = {"consent": self.name, "dob": self.dob, "gender": self.gender,
                "photo": self.photo_version or None, "country": self.country}
        return next((s for s in STEPS if done[s] is None), None)

    def current_step(self) -> str | None:
        if self.status == "new":
            return self.missing_step()
        return self.step

    @property
    def age(self) -> int | None:
        return age_on(self.dob) if self.dob else None


@dataclass
class Chat:
    id: int
    user_a: int
    user_b: int
    alias_a: str
    alias_b: str
    sent_a: int
    sent_b: int
    stage: int                  # 0 strong blur, 1 lighter blur, 2 revealed
    ended_at: str | None

    @classmethod
    def from_row(cls, r) -> "Chat":
        return cls(**{k: r[k] for k in ("id", "user_a", "user_b", "alias_a", "alias_b",
                                         "sent_a", "sent_b", "stage", "ended_at")})

    def other(self, uid: int) -> int:
        return self.user_b if uid == self.user_a else self.user_a

    def alias(self, uid: int) -> str:
        return self.alias_a if uid == self.user_a else self.alias_b

    def sent(self, uid: int) -> int:
        return self.sent_a if uid == self.user_a else self.sent_b

    def has(self, uid: int) -> bool:
        return uid in (self.user_a, self.user_b)
