# SG Car Parking Finder bot

A Telegram bot that puts live Singapore carpark availability in a chat, and
keeps a list of saved carparks in step with the web app at
[sgcars.uwuapps.org](https://sgcars.uwuapps.org).

Built on [Telethon](https://docs.telethon.dev). Availability comes straight
from LTA DataMall, so the bot keeps answering even when the website is down.

New here? [SETUP.md](SETUP.md) walks through BotFather, the database and the
first run. This file explains what the bot does and how to keep it running.

---

## What it does

- **Look up a carpark** by code, building name or road name, with live lots
- **Find what is nearby** by sharing a location in the chat
- **Save favourites** that follow you to the web app on every linked device
- **Get an alert** when a saved carpark frees up
- **Recover your favourites** with backup codes if Telegram is out of reach

## Commands

| Command | What it does |
| --- | --- |
| `/start` | What the bot does and the full command list |
| `/link` | Link this Telegram account to your portal account to sync favourites |
| `/unlink` | Remove the link |
| `/fav` | View and manage your saved carparks |
| `/alerts` | Get notified when a saved carpark frees up |
| `/help` | Show the command list again |

You do not need a command for the two most common things:

- Send **`HE12`**, **`Toa Payoh`** or **`Orchard Road`** and the bot looks it up.
  A carpark code shows every lot type at that carpark. A name that matches no
  carpark is geocoded, and the bot lists whatever is closest to it.
- **Share your location** in the chat and the bot lists the closest carparks.

Every carpark comes with three buttons. **Favourite** saves it, **Navigate**
turns into a choice of Google Maps or Waze, and **Alert me** watches it for
you.

---

## How linking works

Linking is always started from the website, so that the browser being synced
is the one that gets connected.

1. On the site, open the sync panel in the header and choose **Link Telegram**.
2. The site mints a single use token and sends you to
   `https://t.me/uwusgcarpark_bot?start=<token>`.
3. Pressing **Start** hands the token to the bot, which spends it, attaches
   that browser session and merges the two lists of favourites.
4. The page notices within a few seconds and switches to synced mode.

Some details worth knowing:

- **Merging never duplicates.** Favourites saved on the device and favourites
  saved in the bot are combined on `carpark_id` plus `lot_type`.
- **One Telegram account, many browsers.** Link a phone, a laptop and a tablet
  and they all share one list.
- **No accounts anywhere.** There is no sign up, no password and no user
  table. A browser is identified by a random session id it generates itself,
  and favourites belong to a Telegram user id.
- **Unlinked browsers are untouched.** Until a browser is linked its
  favourites live in local storage only and never reach the server.

## Backup codes

Backup codes are the way back to your favourites when you cannot open
Telegram. They unlock nothing else.

Codes are requested on the website, never in chat. The bot then asks you to
approve the request before anything is generated:

1. The site asks for a set and starts waiting.
2. The bot messages you with **Approve** and **Not me**.
3. On approve, the bot generates ten codes, stores only their hashes, and
   hands the plaintext to the waiting page.
4. The page shows them once. They are never put in your Telegram history, and
   a new set replaces any older one.

Enter a code on the site under **Restore** to attach that browser to your
favourites again. Each code works once, and the bot tells you whenever one is
used so an unexpected message is a real warning sign.

Codes look like `ABCDE-FGHJK-MNPQRS`. The alphabet leaves out `I`, `L`, `O`,
`0` and `1`, and input is normalised, so case, spaces and stray dashes do not
matter.

---

## Running it on Debian 13

### Install

```bash
sudo apt update
sudo apt install -y python3 python3-venv git tmux

git clone https://github.com/<you>/sgcars-parking.git
cd sgcars-parking/telegram-bot

python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

cp .env.example .env
nano .env          # fill in the values, see SETUP.md
chmod +x run.sh
```

### Start it in tmux

```bash
./run.sh              # start, or attach if it is already running
./run.sh status
./run.sh logs         # follow logs without attaching
./run.sh restart
./run.sh stop
```

Attach with `tmux attach -t sgcarpark` and detach with `Ctrl-b` then `d`.
Detaching leaves the bot running. The script refuses to start without a
`.env` and a virtualenv, so a missing config fails loudly instead of quietly.

Logs are written to `logs/bot.log` as well as the tmux pane.

To run it by hand instead:

```bash
.venv/bin/python bot.py
```

### Keeping it up after a reboot

tmux does not survive a reboot on its own. Either start it from cron:

```cron
@reboot /home/youruser/sgcars-parking/telegram-bot/run.sh
```

Or, if you would rather have systemd supervise it, run `bot.py` directly from
a unit file. The bot handles `SIGTERM` and shuts down cleanly either way.

### Updating

```bash
cd sgcars-parking && git pull
cd telegram-bot
.venv/bin/pip install -r requirements.txt
./run.sh restart
```

The SQLite database lives in `data/` and is untouched by an update, so
buttons, alerts and schedules all survive.

---

## Configuration

Everything comes from `.env`. See [.env.example](.env.example) for the file
to copy.

| Variable | Required | What it is |
| --- | --- | --- |
| `TELEGRAM_API_ID` | yes | Numeric id from my.telegram.org |
| `TELEGRAM_API_HASH` | yes | Hash from my.telegram.org |
| `TELEGRAM_BOT_TOKEN` | yes | Token from BotFather |
| `SUPABASE_URL` | yes | Project URL |
| `SUPABASE_SERVICE_KEY` | yes | Service role key, server side only |
| `DONATION_URL` | yes | Where the donate button points |
| `LTA_ACCOUNT_KEY` | yes | DataMall account key |
| `BOT_USERNAME` | no | Defaults to `uwusgcarpark_bot` |
| `WEBAPP_URL` | no | Defaults to `https://sgcars.uwuapps.org` |
| `DATA_DIR` | no | Defaults to `./data` |
| `DATABASE_PATH` | no | Defaults to `./data/bot.sqlite3` |
| `SESSION_PATH` | no | Defaults to `./data/bot-session` |
| `NOMINATIM_USER_AGENT` | no | Sent when geocoding |
| `LOG_LEVEL` | no | `INFO` by default, `DEBUG` while investigating |

`LTA_ACCOUNT_KEY` is not in the original brief but the bot cannot work
without it, because it reads DataMall directly rather than going through the
website.

---

## How it is built

| File | Job |
| --- | --- |
| `bot.py` | Entry point, sign in, wiring, clean shutdown |
| `config.py` | Reads and validates the environment |
| `storage.py` | SQLite: buttons, jobs, alerts, carpark cache, chats |
| `supabase_api.py` | PostgREST calls for the state the website shares |
| `datamall.py` | LTA DataMall paging and Nominatim geocoding |
| `codes.py` | Backup code generation and hashing |
| `render.py` | The `Rich` message builder and all message formatting |
| `reply.py` | Sends and edits Telegram Rich Messages through the raw TL requests |
| `handlers.py` | Commands, free text, locations, callbacks |
| `scheduler.py` | The job loop |

### Buttons that never go stale

Telegram allows 64 bytes of callback data, which is not enough for a real
payload, and anything held in memory dies with the process. So every button
writes its payload to the `buttons` table and carries only `b:<short id>`.

Pressing a button looks the row up, checks it belongs to the person pressing
it, and acts. Rows are never deleted, so a button from months ago still works
after any number of restarts. A row that has genuinely gone, such as after a
database wipe, gets a polite message rather than silence.

### Scheduling in SQLite

Every recurring task is a row in `jobs` with its own interval and next run
time. The loop asks SQLite what is due, runs it, and writes the next run
time back.

| Job | Every | What it does |
| --- | --- | --- |
| `refresh_carparks` | 60s | Pages the DataMall feed into the cache |
| `check_alerts` | 120s | Notifies on alerts that have just come free |
| `poll_backup_requests` | 10s | Asks for approval on new code requests |
| `poll_notifications` | 15s | Delivers messages the website queued |
| `maintenance` | 1h | Expires tokens, requests and old event keys |

Because the due time is in the database and not in memory, a restart never
loses a schedule and never fires a burst of catch up runs.

Alerts fire on a transition, not on a level. You get one message when a
carpark crosses your threshold, then nothing until it fills up and frees
again, with a fifteen minute cooldown on top. A stale cache is never allowed
to trigger anything.

### Polling rather than webhooks

The website writes rows and the bot reads them. Nothing on the VPS listens on
a port, so the bot needs no inbound firewall rule, no domain and no
certificate.

### What lives where

SQLite on the VPS holds everything only the bot needs: buttons, jobs, alerts,
the carpark cache and the chat directory.

Supabase holds only what the website and the bot both have to see: link
tokens, session links, favourites, backup codes and approval requests. The
tables are created by
[`main-site/migrations/0001_sgcarpark_telegram_sync.sql`](../main-site/migrations/0001_sgcarpark_telegram_sync.sql).

---

## Security notes

- The **service role key bypasses row level security**. Keep it on the VPS
  and in Vercel's environment. It must never reach a browser.
- Every table has RLS switched on with **no policies**, which denies the anon
  and authenticated keys outright. Adding a policy would expose those rows to
  the browser, so do not add one without meaning to.
- A **session id is a bearer token** for one list of favourites. That is a
  deliberate trade for having no accounts. It is 24 random bytes, it stays in
  local storage, and the worst it can do is read and write saved carparks.
- **Backup codes are stored as PBKDF2-SHA256 hashes** with a per code salt and
  120,000 iterations. The five character selector is public so a lookup is one
  indexed read. The plaintext exists only in the approval row, for a few
  minutes, until the page collects it.
- Recovery is rate limited to **eight attempts per session per hour**. The real
  defence is the entropy of the codes, since a new session id is free to make.
- Callback buttons check the presser against the owner recorded on the row.
- The bot **only works in private chats**. Messages from anywhere else are
  ignored, and only a private chat is ever recorded as the place to reach
  someone, so an approval prompt or a warning can never surface in a group.
  Allow Groups is switched off in BotFather as well.

---

## Troubleshooting

**It exits with a configuration error.** The message names the missing
variable. Check `.env` sits next to `bot.py`.

**`DataMall returned no carparks`.** Usually a wrong or throttled
`LTA_ACCOUNT_KEY`. Lookups keep serving the last good cache in the meantime.

**Buttons say they are no longer on file.** The `buttons` table was lost,
which normally means `data/` was deleted. Send `/start` for a fresh set.

**Approval messages never arrive.** The bot can only message someone who has
started a chat with it, so the account must have pressed Start at least once.
Check `poll_backup_requests` in the log.

**The site never notices the link.** Confirm `TELEGRAM_BOT_USERNAME` on Vercel
matches the real username, and that both sides point at the same Supabase
project.

**Checking on the jobs.** Every job records its last run, last success and
last error:

```bash
sqlite3 data/bot.sqlite3 "SELECT name, runs, failures, last_error FROM jobs;"
```

---

## Licence

MIT, the same as the rest of the repository.
