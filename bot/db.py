"""SQLite storage. Every piece of state lives here, keyed by the Telegram user ID, so it is the
same whichever bot a person talks to and survives restarts.

One connection, and one lock around every method: each method is a short transaction with no
Telegram calls inside, so state changes (matching above all) are atomic."""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import aiosqlite

from .models import Chat, User

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id               INTEGER PRIMARY KEY,           -- Telegram user ID
    status           TEXT    NOT NULL DEFAULT 'new',
    step             TEXT,
    name             TEXT,
    dob              TEXT,
    gender           TEXT,
    country          TEXT,
    country_verified INTEGER NOT NULL DEFAULT 0,
    photo_version    INTEGER NOT NULL DEFAULT 0,
    last_bot_id      INTEGER,
    created_at       TEXT    NOT NULL,
    updated_at       TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS user_bots (              -- which of our bots each person has started
    user_id  INTEGER NOT NULL,
    bot_id   INTEGER NOT NULL,
    blocked  INTEGER NOT NULL DEFAULT 0,
    seen_at  TEXT    NOT NULL,
    PRIMARY KEY (user_id, bot_id)
);
CREATE TABLE IF NOT EXISTS queue (
    user_id INTEGER PRIMARY KEY,
    since   TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS chats (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_a     INTEGER NOT NULL,
    user_b     INTEGER NOT NULL,
    alias_a    TEXT    NOT NULL,
    alias_b    TEXT    NOT NULL,
    sent_a     INTEGER NOT NULL DEFAULT 0,
    sent_b     INTEGER NOT NULL DEFAULT 0,
    counted_at_a REAL,                              -- when each person's last counted message came (unix time)
    counted_at_b REAL,
    stage      INTEGER NOT NULL DEFAULT 0,
    started_at TEXT    NOT NULL,
    ended_at   TEXT,
    ended_by   INTEGER,
    end_reason TEXT
);
CREATE INDEX IF NOT EXISTS chats_open_a ON chats(user_a) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS chats_open_b ON chats(user_b) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS chats_pair ON chats(user_a, user_b, ended_at);
-- message numbers only (never content), so replies and edits reach the right copy; cleared when the chat ends
CREATE TABLE IF NOT EXISTS msg_links (
    user_id     INTEGER NOT NULL,
    bot_id      INTEGER NOT NULL,
    msg_id      INTEGER NOT NULL,
    chat_id     INTEGER NOT NULL,
    peer_bot_id INTEGER NOT NULL,
    peer_msg_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, bot_id, msg_id)
);
CREATE INDEX IF NOT EXISTS msg_links_chat ON msg_links(chat_id);
-- Telegram file IDs only work in the bot that made them: one cached upload per bot
CREATE TABLE IF NOT EXISTS photo_files (
    user_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    level   INTEGER NOT NULL,
    bot_id  INTEGER NOT NULL,
    file_id TEXT    NOT NULL,
    PRIMARY KEY (user_id, version, level, bot_id)
);
CREATE TABLE IF NOT EXISTS blocks (
    user_id    INTEGER NOT NULL,
    other_id   INTEGER NOT NULL,
    created_at TEXT    NOT NULL,
    PRIMARY KEY (user_id, other_id)
);
CREATE TABLE IF NOT EXISTS reports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER NOT NULL,
    reporter   INTEGER NOT NULL,
    reported   INTEGER NOT NULL,
    created_at TEXT    NOT NULL,
    resolved_at TEXT,                               -- set when an admin bans or dismisses
    resolution  TEXT,
    resolved_by INTEGER
);
"""

EDITABLE = {"status", "step", "name", "dob", "gender", "country", "country_verified", "photo_version"}


def now_iso(at: datetime | None = None) -> str:
    return (at or datetime.now(timezone.utc)).isoformat(timespec="seconds")


@dataclass
class Search:
    outcome: str                        # in_chat | waiting | queued | matched
    chat: Chat | None = None
    expired: list[int] = field(default_factory=list)   # searches dropped for being too old
    partner_since: str | None = None                    # when the person matched had started searching


class DB:
    def __init__(self, conn: aiosqlite.Connection):
        self._c = conn
        self._lock = asyncio.Lock()
        self.clock = time.time          # replaceable in tests

    @classmethod
    async def open(cls, path: Path) -> "DB":
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        conn = await aiosqlite.connect(path, isolation_level=None)
        conn.row_factory = aiosqlite.Row
        for pragma in ("journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=5000"):
            await conn.execute(f"PRAGMA {pragma}")
        await conn.executescript(SCHEMA)
        await cls._migrate(conn)
        return cls(conn)

    @staticmethod
    async def _migrate(conn) -> None:
        """Columns added after the first version, for databases made before them."""
        added = {"chats": {"counted_at_a": "REAL", "counted_at_b": "REAL"},
                 "reports": {"resolved_at": "TEXT", "resolution": "TEXT", "resolved_by": "INTEGER"}}
        for table, columns in added.items():
            have = {r[1] for r in await (await conn.execute(f"PRAGMA table_info({table})")).fetchall()}
            for col, kind in columns.items():
                if col not in have:
                    await conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")

    async def close(self) -> None:
        async with self._lock:
            await self._c.close()

    @asynccontextmanager
    async def _tx(self):
        async with self._lock:
            await self._c.execute("BEGIN IMMEDIATE")
            try:
                yield self._c
            except BaseException:
                await self._c.execute("ROLLBACK")
                raise
            await self._c.execute("COMMIT")

    @staticmethod
    async def _one(c, sql, params=()):
        return await (await c.execute(sql, params)).fetchone()

    @staticmethod
    async def _all(c, sql, params=()):
        return await (await c.execute(sql, params)).fetchall()

    # ---- users -------------------------------------------------------------------------------

    async def _user(self, c, uid: int) -> User | None:
        row = await self._one(c, "SELECT * FROM users WHERE id = ?", (uid,))
        return User.from_row(row) if row else None

    async def touch(self, uid: int, bot_id: int) -> User:
        """Called for every update: creates the person on first contact and remembers that they
        use this bot (and that it's the one to reach them through now)."""
        now = now_iso()
        async with self._tx() as c:
            await c.execute("INSERT INTO users (id, last_bot_id, created_at, updated_at) VALUES (?, ?, ?, ?) "
                            "ON CONFLICT(id) DO UPDATE SET last_bot_id = excluded.last_bot_id",
                            (uid, bot_id, now, now))
            await c.execute("INSERT INTO user_bots (user_id, bot_id, blocked, seen_at) VALUES (?, ?, 0, ?) "
                            "ON CONFLICT(user_id, bot_id) DO UPDATE SET blocked = 0, seen_at = excluded.seen_at",
                            (uid, bot_id, now))
            return await self._user(c, uid)

    async def get_user(self, uid: int) -> User | None:
        async with self._lock:
            return await self._user(self._c, uid)

    async def update_user(self, uid: int, **fields) -> User:
        bad = set(fields) - EDITABLE
        if bad:
            raise ValueError(f"not editable: {bad}")
        values = [v.isoformat() if isinstance(v, date) else int(v) if isinstance(v, bool) else v
                  for v in fields.values()]
        sets = ", ".join(f"{k} = ?" for k in fields)
        async with self._tx() as c:
            await c.execute(f"UPDATE users SET {sets}, updated_at = ? WHERE id = ?", (*values, now_iso(), uid))
            return await self._user(c, uid)

    async def set_photo(self, uid: int, version: int) -> User:
        async with self._tx() as c:
            await c.execute("UPDATE users SET photo_version = ?, updated_at = ? WHERE id = ?", (version, now_iso(), uid))
            await c.execute("DELETE FROM photo_files WHERE user_id = ? AND version != ?", (uid, version))
            return await self._user(c, uid)

    async def mark_underage(self, uid: int, born: date) -> None:
        """Final: the birthday is kept so a different date can't be tried later, in any bot."""
        async with self._tx() as c:
            await c.execute("UPDATE users SET status = 'underage', dob = ?, name = NULL, step = NULL, "
                            "updated_at = ? WHERE id = ?", (born.isoformat(), now_iso(), uid))

    async def delete_account(self, uid: int) -> Chat | None:
        """Removes the profile but keeps the ID and birthday (the age check can't be bypassed by
        signing up again). Returns the chat it ended, if any."""
        async with self._tx() as c:
            chat = await self._end_open_chat(c, uid, "deleted")
            await c.execute("DELETE FROM queue WHERE user_id = ?", (uid,))
            await c.execute("DELETE FROM photo_files WHERE user_id = ?", (uid,))
            await c.execute("UPDATE users SET status = 'new', step = NULL, name = NULL, gender = NULL, "
                            "country = NULL, country_verified = 0, photo_version = 0, updated_at = ? "
                            "WHERE id = ? AND status IN ('new', 'active')", (now_iso(), uid))
            return chat

    async def set_status(self, uid: int, status: str) -> Chat | None:
        """For /ban and /unban. Never touches anyone marked under 18: that's final."""
        async with self._tx() as c:
            row = await self._one(c, "SELECT status FROM users WHERE id = ?", (uid,))
            if row is None or row[0] == "underage":
                return None
            chat = await self._end_open_chat(c, uid, status) if status == "banned" else None
            if status == "banned":
                await c.execute("DELETE FROM queue WHERE user_id = ?", (uid,))
            await c.execute("UPDATE users SET status = ?, step = NULL, updated_at = ? WHERE id = ?",
                            (status, now_iso(), uid))
            return chat

    # ---- reaching people through whichever bot they use --------------------------------------

    async def delivery_bots(self, uid: int) -> list[int]:
        """Bots this person has started and not blocked: the one they used last comes first."""
        async with self._lock:
            rows = await self._all(
                self._c,
                "SELECT ub.bot_id FROM user_bots ub JOIN users u ON u.id = ub.user_id "
                "WHERE ub.user_id = ? AND ub.blocked = 0 "
                "ORDER BY ub.bot_id = u.last_bot_id DESC, ub.seen_at DESC", (uid,))
            return [r[0] for r in rows]

    async def set_blocked(self, uid: int, bot_id: int, blocked: bool) -> None:
        """Someone who has blocked every one of our bots can't be reached, so they leave the queue."""
        async with self._tx() as c:
            await c.execute("UPDATE user_bots SET blocked = ? WHERE user_id = ? AND bot_id = ?",
                            (int(blocked), uid, bot_id))
            if blocked and not await self._one(c, "SELECT 1 FROM user_bots WHERE user_id = ? AND blocked = 0", (uid,)):
                await c.execute("DELETE FROM queue WHERE user_id = ?", (uid,))

    async def photo_file(self, uid: int, version: int, level: int, bot_id: int) -> str | None:
        async with self._lock:
            row = await self._one(self._c, "SELECT file_id FROM photo_files WHERE user_id = ? AND version = ? "
                                           "AND level = ? AND bot_id = ?", (uid, version, level, bot_id))
            return row[0] if row else None

    async def save_photo_file(self, uid: int, version: int, level: int, bot_id: int, file_id: str) -> None:
        async with self._tx() as c:
            await c.execute("INSERT OR REPLACE INTO photo_files VALUES (?, ?, ?, ?, ?)",
                            (uid, version, level, bot_id, file_id))

    # ---- searching and chats -----------------------------------------------------------------

    async def _open_chat(self, c, uid: int) -> Chat | None:
        row = await self._one(c, "SELECT * FROM chats WHERE ended_at IS NULL AND user_a = ? UNION ALL "
                                 "SELECT * FROM chats WHERE ended_at IS NULL AND user_b = ? LIMIT 1", (uid, uid))
        return Chat.from_row(row) if row else None

    async def _end_open_chat(self, c, uid: int, reason: str) -> Chat | None:
        chat = await self._open_chat(c, uid)
        if chat:
            await self._end(c, chat.id, uid, reason)
        return chat

    async def _end(self, c, chat_id: int, by: int | None, reason: str) -> bool:
        cur = await c.execute("UPDATE chats SET ended_at = ?, ended_by = ?, end_reason = ? "
                              "WHERE id = ? AND ended_at IS NULL", (now_iso(), by, reason, chat_id))
        await c.execute("DELETE FROM msg_links WHERE chat_id = ?", (chat_id,))
        return cur.rowcount == 1

    async def active_chat(self, uid: int) -> Chat | None:
        async with self._lock:
            return await self._open_chat(self._c, uid)

    async def get_chat(self, chat_id: int) -> Chat | None:
        async with self._lock:
            row = await self._one(self._c, "SELECT * FROM chats WHERE id = ?", (chat_id,))
            return Chat.from_row(row) if row else None

    async def is_searching(self, uid: int) -> bool:
        async with self._lock:
            return await self._one(self._c, "SELECT 1 FROM queue WHERE user_id = ?", (uid,)) is not None

    async def search(self, uid: int, *, queue_cutoff: str, rematch_cutoff: str,
                     aliases: tuple[str, str], active_cutoffs: list[str] = ()) -> Search:
        """Pair this person with someone in the queue, or put them in it. No filters, except that
        people who blocked each other, or just chatted, aren't paired.

        Who goes first: the people active most recently, in groups (active_cutoffs, newest first,
        e.g. now-5min, now-10min, now-15min, now-20min: seen in the last 0-5 minutes is group 0,
        5-10 group 1 ... anyone older comes last), and within a group whoever started searching
        first. "Active" is the last message or button press in any of our bots."""
        now = now_iso()
        async with self._tx() as c:
            chat = await self._open_chat(c, uid)
            if chat:
                return Search("in_chat", chat)
            expired = [r[0] for r in await self._all(
                c, "SELECT user_id FROM queue WHERE since < ? AND user_id != ?", (queue_cutoff, uid))]
            if expired:
                await c.execute(f"DELETE FROM queue WHERE user_id IN ({','.join('?' * len(expired))})", expired)
            already_waiting = await self._one(c, "SELECT 1 FROM queue WHERE user_id = ?", (uid,)) is not None
            rank = " ".join(f"WHEN last_seen > :a{i} THEN {i}" for i in range(len(active_cutoffs)))
            rank = f"CASE {rank} ELSE {len(active_cutoffs)} END" if active_cutoffs else "0"
            row = await self._one(c, f"""
                SELECT user_id, since FROM (
                SELECT q.user_id, q.since,
                       (SELECT MAX(ub.seen_at) FROM user_bots ub WHERE ub.user_id = q.user_id) AS last_seen
                FROM queue q JOIN users u ON u.id = q.user_id
                WHERE q.user_id != :me AND u.status = 'active'
                  AND NOT EXISTS (SELECT 1 FROM blocks b WHERE (b.user_id = :me AND b.other_id = q.user_id)
                                                          OR (b.user_id = q.user_id AND b.other_id = :me))
                  AND NOT EXISTS (SELECT 1 FROM chats ch WHERE ch.ended_at > :recent
                                  AND ((ch.user_a = :me AND ch.user_b = q.user_id)
                                    OR (ch.user_b = :me AND ch.user_a = q.user_id)))
                  AND NOT EXISTS (SELECT 1 FROM chats ch WHERE ch.ended_at IS NULL
                                  AND (ch.user_a = q.user_id OR ch.user_b = q.user_id))
                ) ORDER BY {rank}, since, user_id LIMIT 1""",
                {"me": uid, "recent": rematch_cutoff, **{f"a{i}": t for i, t in enumerate(active_cutoffs)}})
            if row is None:
                if already_waiting:
                    return Search("waiting", expired=expired)
                await c.execute("INSERT INTO queue (user_id, since) VALUES (?, ?)", (uid, now))
                return Search("queued", expired=expired)
            other, other_since = row[0], row[1]
            await c.execute("DELETE FROM queue WHERE user_id IN (?, ?)", (uid, other))
            cur = await c.execute("INSERT INTO chats (user_a, user_b, alias_a, alias_b, started_at) "
                                  "VALUES (?, ?, ?, ?, ?)", (other, uid, aliases[0], aliases[1], now))
            row = await self._one(c, "SELECT * FROM chats WHERE id = ?", (cur.lastrowid,))
            return Search("matched", Chat.from_row(row), expired, other_since)

    async def cancel_match(self, chat_id: int, requeue: dict[int, str]) -> None:
        """A match that never really started (a card couldn't be delivered): remove it entirely, so
        it doesn't count as having chatted, and put `requeue` people (id: original queue time) back."""
        async with self._tx() as c:
            await c.execute("DELETE FROM chats WHERE id = ? AND sent_a = 0 AND sent_b = 0", (chat_id,))
            await c.execute("UPDATE chats SET ended_at = ?, end_reason = 'unreachable' WHERE id = ? "
                            "AND ended_at IS NULL", (now_iso(), chat_id))
            await c.execute("DELETE FROM msg_links WHERE chat_id = ?", (chat_id,))
            for uid, since in requeue.items():
                if not await self._open_chat(c, uid):
                    await c.execute("INSERT OR IGNORE INTO queue (user_id, since) VALUES (?, ?)", (uid, since))

    async def enqueue(self, uid: int) -> bool:
        async with self._tx() as c:
            if await self._open_chat(c, uid):
                return False
            await c.execute("INSERT OR IGNORE INTO queue (user_id, since) VALUES (?, ?)", (uid, now_iso()))
            return True

    async def start_edit(self, uid: int, step: str) -> bool:
        """Starts editing the photo or country, unless a chat is open: one step, so a match can't
        slip in between the check and the edit. Also stops any search."""
        async with self._tx() as c:
            if await self._open_chat(c, uid):
                return False
            await c.execute("DELETE FROM queue WHERE user_id = ?", (uid,))
            await c.execute("UPDATE users SET step = ?, updated_at = ? WHERE id = ? AND status = 'active'",
                            (step, now_iso(), uid))
            return True

    async def cancel_search(self, uid: int) -> bool:
        async with self._tx() as c:
            return (await c.execute("DELETE FROM queue WHERE user_id = ?", (uid,))).rowcount == 1

    async def end_chat(self, chat_id: int, by: int | None, reason: str) -> bool:
        """True if this call ended it (False if it had already ended)."""
        async with self._tx() as c:
            return await self._end(c, chat_id, by, reason)

    async def count_message(self, chat_id: int, uid: int, blur_at: int, reveal_at: int,
                            gaps: tuple[float, float] = (0, 0)) -> tuple[Chat, int | None]:
        """Counts the message towards the unlocks if it came long enough after the sender's last
        counted one: gaps[0] seconds while they have fewer than blur_at counted, gaps[1] until
        reveal_at, then no gap. (Every message is delivered either way; this only stops bursts
        from rushing the reveal.) Returns the chat and the new stage if this message moved it on,
        exactly once per stage even if both people write at the same moment."""
        now = self.clock()
        async with self._tx() as c:
            chat = Chat.from_row(await self._one(c, "SELECT * FROM chats WHERE id = ?", (chat_id,)))
            side = "a" if uid == chat.user_a else "b"
            sent = chat.sent(uid)
            last = (await self._one(c, f"SELECT counted_at_{side} FROM chats WHERE id = ?", (chat_id,)))[0]
            gap = gaps[0] if sent < blur_at else gaps[1] if sent < reveal_at else 0
            if chat.ended_at is not None or (last is not None and now - last < gap):
                return chat, None
            await c.execute(f"UPDATE chats SET sent_{side} = sent_{side} + 1, counted_at_{side} = ? WHERE id = ?",
                            (now, chat_id))
            chat = Chat.from_row(await self._one(c, "SELECT * FROM chats WHERE id = ?", (chat_id,)))
            low = min(chat.sent_a, chat.sent_b)
            target = 2 if low >= reveal_at else 1 if low >= blur_at else 0
            if chat.ended_at is None and target > chat.stage:
                await c.execute("UPDATE chats SET stage = ? WHERE id = ?", (target, chat_id))
                chat.stage = target
                return chat, target
            return chat, None

    async def link(self, chat_id: int, uid: int, bot_id: int, msg_id: int,
                   peer: int, peer_bot: int, peer_msg: int) -> None:
        async with self._tx() as c:
            await c.executemany("INSERT OR REPLACE INTO msg_links VALUES (?, ?, ?, ?, ?, ?)", [
                (uid, bot_id, msg_id, chat_id, peer_bot, peer_msg),
                (peer, peer_bot, peer_msg, chat_id, bot_id, msg_id)])

    async def peer_message(self, uid: int, bot_id: int, msg_id: int) -> tuple[int, int] | None:
        """(bot, message) holding the other person's copy of this message."""
        async with self._lock:
            row = await self._one(self._c, "SELECT peer_bot_id, peer_msg_id FROM msg_links "
                                           "WHERE user_id = ? AND bot_id = ? AND msg_id = ?", (uid, bot_id, msg_id))
            return (row[0], row[1]) if row else None

    # ---- safety ------------------------------------------------------------------------------

    async def block(self, uid: int, other: int) -> None:
        async with self._tx() as c:
            await c.execute("INSERT OR IGNORE INTO blocks VALUES (?, ?, ?)", (uid, other, now_iso()))

    async def report(self, chat_id: int, reporter: int, reported: int) -> int:
        async with self._tx() as c:
            await c.execute("INSERT OR IGNORE INTO blocks VALUES (?, ?, ?)", (reporter, reported, now_iso()))
            row = await self._one(c, "SELECT id FROM reports WHERE chat_id = ? AND reporter = ?", (chat_id, reporter))
            if row:
                return row[0]
            cur = await c.execute("INSERT INTO reports (chat_id, reporter, reported, created_at) VALUES (?, ?, ?, ?)",
                                  (chat_id, reporter, reported, now_iso()))
            return cur.lastrowid

    # ---- admin -------------------------------------------------------------------------------

    async def get_report(self, report_id: int):
        async with self._lock:
            return await self._one(self._c, "SELECT * FROM reports WHERE id = ?", (report_id,))

    async def next_open_report(self, after_id: int = 0):
        """Oldest open report after this one (wrapping round to the start)."""
        async with self._lock:
            return (await self._one(self._c, "SELECT * FROM reports WHERE resolved_at IS NULL AND id > ? "
                                             "ORDER BY id LIMIT 1", (after_id,))
                    or await self._one(self._c, "SELECT * FROM reports WHERE resolved_at IS NULL "
                                                "ORDER BY id LIMIT 1"))

    async def resolve_reports(self, by: int, resolution: str, *, report_id: int | None = None,
                              reported: int | None = None) -> int:
        """Closes one report, or every open report against a user. Returns how many closed."""
        where, arg = ("id = ?", report_id) if report_id is not None else ("reported = ?", reported)
        async with self._tx() as c:
            cur = await c.execute(f"UPDATE reports SET resolved_at = ?, resolution = ?, resolved_by = ? "
                                  f"WHERE {where} AND resolved_at IS NULL", (now_iso(), resolution, by, arg))
            return cur.rowcount

    async def user_summary(self, uid: int) -> dict:
        async with self._lock:
            c = self._c
            one = lambda sql: self._one(c, sql, (uid,) * sql.count("?"))  # noqa: E731
            return {
                "chats": (await one("SELECT COUNT(*) FROM chats WHERE user_a = ? OR user_b = ?"))[0],
                "reports_open": (await one("SELECT COUNT(*) FROM reports WHERE reported = ? "
                                           "AND resolved_at IS NULL"))[0],
                "reports_total": (await one("SELECT COUNT(*) FROM reports WHERE reported = ?"))[0],
                "reports_made": (await one("SELECT COUNT(*) FROM reports WHERE reporter = ?"))[0],
                "bots": (await one("SELECT COUNT(*) FROM user_bots WHERE user_id = ? AND blocked = 0"))[0],
                "last_seen": (await one("SELECT MAX(seen_at) FROM user_bots WHERE user_id = ?"))[0],
                "joined": (await one("SELECT created_at FROM users WHERE id = ?"))[0],
                "in_chat": await self._open_chat(c, uid) is not None,
                "searching": (await one("SELECT COUNT(*) FROM queue WHERE user_id = ?"))[0] > 0,
            }

    async def banned(self, limit: int = 20) -> list[User]:
        async with self._lock:
            rows = await self._all(self._c, "SELECT * FROM users WHERE status = 'banned' "
                                            "ORDER BY updated_at DESC LIMIT ?", (limit,))
            return [User.from_row(r) for r in rows]

    async def remove_photo(self, uid: int) -> Chat | None:
        """An admin took the photo down: they must add a new one before they can match again."""
        async with self._tx() as c:
            chat = await self._end_open_chat(c, uid, "photo_removed")
            await c.execute("DELETE FROM queue WHERE user_id = ?", (uid,))
            await c.execute("DELETE FROM photo_files WHERE user_id = ?", (uid,))
            await c.execute("UPDATE users SET photo_version = 0, step = NULL, updated_at = ?, "
                            "status = CASE status WHEN 'active' THEN 'new' ELSE status END WHERE id = ?",
                            (now_iso(), uid))
            return chat

    async def stats(self) -> dict:
        async with self._lock:
            c = self._c
            by_status = dict(await self._all(c, "SELECT status, COUNT(*) FROM users GROUP BY status"))
            one = lambda sql: self._one(c, sql)  # noqa: E731
            return {
                "users": by_status,
                "searching": (await one("SELECT COUNT(*) FROM queue"))[0],
                "open_chats": (await one("SELECT COUNT(*) FROM chats WHERE ended_at IS NULL"))[0],
                "chats_24h": (await one("SELECT COUNT(*) FROM chats WHERE started_at > "
                                        "strftime('%Y-%m-%dT%H:%M:%S', 'now', '-1 day')"))[0],
                "reports": (await one("SELECT COUNT(*) FROM reports"))[0],
                "open_reports": (await one("SELECT COUNT(*) FROM reports WHERE resolved_at IS NULL"))[0],
            }
