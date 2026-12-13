# telegram-date

Anonymous one-to-one dating chats on Telegram, run through several bots that share one account
system. Built with aiogram 3 and SQLite.

## How it works

- **Sign-up**: approve the use of your Telegram name, give your birthday (your Telegram birthday
  is used when bots can see it; under 18 is refused for good), gender, a photo (your Telegram
  profile picture or a new one) and country. A typed country shows as *unverified*; a shared
  **live** location shows it as *verified*. Only the country is kept, never the location.
- **Matching**: no filters. The people active most recently go first, in 5-minute groups
  (last message or tap in any of the bots 0-5 minutes ago, then 5-10, 10-15, 15-20, then everyone
  else); within a group, whoever started searching first. Never people you blocked or reported (or
  who blocked you), and not the same person again within 2 hours.
- **In a chat** you see a random name (a star, constellation or moon), gender, age, flag and
  country, and a heavily blurred photo. Text only, and screenshots/forwarding are blocked.
- **10 messages each**: the photo is sent again, less blurred.
- **20 messages each**: clear photo and real name; photos, voice, stickers and files can be sent.
- **Pace**: every message is delivered at once, but it only counts towards those numbers if it
  comes at least 8 seconds after your last counted one (4 seconds after your first 10), so a
  burst of "a a a a" can't rush the reveal.

### One account, many bots

Everything is keyed by the Telegram user ID in one database, so a person can start in one bot
and carry on in another, and restarts lose nothing. Messages reach each person through the bot
they used last (falling back to their other bots if they blocked it). Telegram file IDs only
work in the bot that created them, so files are re-uploaded when the two people use different bots.

## Run it

```bash
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
cp .env.example .env     # put the bot tokens in BOT_TOKENS, your Telegram ID in ADMIN_IDS
.venv/bin/python -m bot
```

Only one copy may run at a time per set of tokens. `deploy/telegram-date.service` is a systemd unit.

Data lives in `data/` (database and photos): back it up, and never commit it or `.env`.

## Commands

`/find`, `/next`, `/stop`, `/report`, `/profile`, `/help`, `/privacy`, `/delete`.
Admins (`ADMIN_IDS`) get an admin menu inside the bots, invisible to everyone else:

- `/admin` opens it: 📊 Stats, 🚩 Reports (open count), 🚫 Banned, 🔎 Look up a user.
- **Reports** come one at a time, oldest first, as the reported person's card (clear photo, name, ID,
  gender, age, country, status, chats, reports against and made). Buttons: ⛔ Ban, ⛔ Ban + remove
  photo, 🖼 Remove photo only, 👌 Dismiss, ⏭ Next. Banning closes every open report against them.
- Every new report is also sent to all admins with a 🔍 Review button.
- `/user <id>` shows anyone's card; `/ban <id>`, `/unban <id>` and `/stats` still work as commands.
- Removing a photo ends their chat and makes them add a new one before they can search again.
- Accounts marked under 18 can't be banned or unbanned: that block is permanent.
- Message content is never shown: the bots don't store it.

## Tests

```bash
uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m pytest
```

The tests drive the real handlers with three fake bots (a fake Telegram that, like the real
one, refuses another bot's file IDs): sign-up across bots, the age rules, matching, relaying,
the 10/20 reveal, replies and edits, restarts, blocked bots, reports and bans.
