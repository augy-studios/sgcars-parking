# Setting up the bot

Start to finish: BotFather, Telegram credentials, the database, the website
and the first run. Allow about twenty minutes.

Work through the parts in order. Each one ends with something you paste into
`.env`, so keep that file open beside you.

---

## 1. Create the bot with BotFather

Open [@BotFather](https://t.me/BotFather) in Telegram and send `/newbot`.

**Name** (the display name, shown at the top of the chat):

```
SG Car Parking Finder
```

**Username** (must end in `bot` and be unique):

```
uwusgcarpark_bot
```

BotFather replies with a token that looks like
`8123456789:AAF...`. That is `TELEGRAM_BOT_TOKEN`. Treat it like a password.
If it ever leaks, send `/revoke` and use the new one.

> The rest of this section uses `/mybots` rather than the older one shot
> commands. Send `/mybots`, pick your bot, and use the menus. Everything below
> can also be set with the direct commands shown in brackets.

### About text

Shown on the bot's profile card, before anyone starts it. 120 characters is
the limit.

`/mybots` then **Edit Bot** then **Edit About** (or `/setabouttext`):

```
Live Singapore carpark availability, saved carparks that sync with the web app, and alerts when lots free up.
```

### Description

Shown in the empty chat, above the Start button. This is the first thing a
new user reads, so it earns its length. 512 characters is the limit.

**Edit Bot** then **Edit Description** (or `/setdescription`):

```
Find a parking space in Singapore without leaving Telegram.

Send a carpark code, a building name or a road name to see live availability. Share your location and I will list the closest carparks to you.

Save the ones you use often and they sync with the web app on every device you link, so your favourites are wherever you are. Set an alert and I will message you the moment lots free up.

Live data from LTA DataMall, refreshed every minute.
```

### Profile picture

**Edit Bot** then **Edit Botpic** (or `/setuserpic`). Upload
`main-site/SCPH-512.png` from this repository so the bot matches the app icon.

### Command list

This is what fills the menu next to the message box. **Edit Bot** then
**Edit Commands** (or `/setcommands`), then paste the whole block in one
message:

```
start - What this bot does and the full command list
link - Link this Telegram account to your portal account to sync favourites
unlink - Remove the link
fav - View and manage your saved carparks
alerts - Get notified when a saved carpark frees up
help - Show this command list again
```

Once the bot is running you can push the same list straight from the code
instead, which keeps it in step with `handlers.py`:

```bash
.venv/bin/python bot.py --sync-commands
```

### Settings that matter

Under **Edit Bot** then **Bot Settings**:

| Setting | Set it to | Why |
| --- | --- | --- |
| Allow Groups | **Disabled** | This is a one to one tool. Approval prompts and backup code warnings are private by nature, and the surest way to keep them private is for the bot never to be in a group at all. |
| Group Privacy | **Enabled** | Belt and braces. Should a group ever be allowed, the bot still sees only its own commands rather than every message. Leave it on. |
| Inline Mode | **Disabled** | Not used. |
| Domain | Leave empty | Login Widget only, not used here. |

The bot ignores anything outside a private chat regardless of these settings,
and only ever records a private chat as the place to reach you. Turning Allow
Groups off simply means the question never arises.

---

## 2. Get the API id and hash

Telethon signs in as a bot but still needs an application id, which is
separate from the bot token.

1. Go to [my.telegram.org](https://my.telegram.org) and log in with your own
   phone number.
2. Open **API development tools**.
3. Fill the form in. App title `SG Car Parking Finder`, short name
   `sgcarpark`, platform Other. The URL field can stay empty.
4. Copy **App api_id** into `TELEGRAM_API_ID` and **App api_hash** into
   `TELEGRAM_API_HASH`.

These belong to your Telegram account rather than to the bot, so the same
pair can serve several bots. Do not publish them.

---

## 3. Get an LTA DataMall key

The bot reads carpark availability directly from LTA.

1. Register at [datamall.lta.gov.sg](https://datamall.lta.gov.sg/content/datamall/en/request-for-api.html).
2. The account key arrives by email, usually within a working day.
3. Put it in `LTA_ACCOUNT_KEY`.

The same key can serve the website and the bot.

---

## 4. Create the Supabase tables

Sync needs one small database that both the website and the bot can reach.

1. Create a project at [supabase.com](https://supabase.com), any region near
   Singapore.
2. Open **SQL Editor**, choose **New query**, paste the whole of
   [`main-site/migrations/0001_sgcarpark_telegram_sync.sql`](../main-site/migrations/0001_sgcarpark_telegram_sync.sql)
   and run it.
3. Open **Project Settings** then **API**, and copy:
   - **Project URL** into `SUPABASE_URL`
   - **service_role** key into `SUPABASE_SERVICE_KEY`

The migration creates seven tables, all prefixed `sgcarpark_`, and switches
row level security on with no policies attached. That denies the anon key
outright and leaves the service role key as the only way in, which is exactly
what you want for tables the browser must never touch directly.

> **The service_role key is not the anon key.** The anon key is safe in a
> browser and will not work here. The service role key bypasses row level
> security, so it belongs only on the VPS and in Vercel's environment
> variables.

---

## 5. Configure the website

The site holds the other half of the flow: it mints link tokens, serves
favourites to linked browsers and verifies backup codes.

In the Vercel project, under **Settings** then **Environment Variables**, add:

| Variable | Value |
| --- | --- |
| `SUPABASE_URL` | The same project URL |
| `SUPABASE_SERVICE_KEY` | The same service role key |
| `TELEGRAM_BOT_USERNAME` | `uwusgcarpark_bot` |

`LTA_ACCOUNT_KEY` should already be there for `/api/carparks`.

`TELEGRAM_BOT_USERNAME` is what builds the deep link
`https://t.me/uwusgcarpark_bot?start=<token>`. It defaults to
`uwusgcarpark_bot`, so you only need to set it if the username ever changes.

Redeploy after adding them. Environment variables are read at build time.

---

## 6. Fill in .env and start the bot

On the VPS:

```bash
cd sgcars-parking/telegram-bot
cp .env.example .env
nano .env
```

Filled in, it looks like this:

```ini
TELEGRAM_API_ID=1234567
TELEGRAM_API_HASH=0123456789abcdef0123456789abcdef
TELEGRAM_BOT_TOKEN=8123456789:AAF...
SUPABASE_URL=https://abcdefghijkl.supabase.co
SUPABASE_SERVICE_KEY=eyJhbGciOi...
DONATION_URL=https://donate.stripe.com/28o2akeAr3hv0DK6oo
LTA_ACCOUNT_KEY=abcdef01-2345-6789-abcd-ef0123456789
BOT_USERNAME=uwusgcarpark_bot
WEBAPP_URL=https://sgcars.uwuapps.org
```

Then install and run, as described in [README.md](README.md):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
chmod +x run.sh
./run.sh
```

A healthy start looks like this:

```
Signed in as @uwusgcarpark_bot (id 8123456789)
Web app https://sgcars.uwuapps.org
Deep link base https://t.me/uwusgcarpark_bot?start=
Persistent buttons on file: 0
Ready. Press Ctrl+C to stop.
Scheduler running with 5 jobs
```

---

## 7. Check it works

Run through this once. It touches every moving part.

1. **Say hello.** Open the bot and press Start. You should get the about text,
   the command list and buttons for the web app and donations.
2. **Look something up.** Send `HE12`, then `Toa Payoh`. Both should come back
   with live lot counts.
3. **Share a location.** Use the paperclip, then Location. You should get the
   closest carparks with distances.
4. **Save one.** Tap **Favourite** on any result, then send `/fav`.
5. **Navigate.** Tap **Navigate**; it should turn into **Google Maps** and
   **Waze** buttons. Check both open.
6. **Link a browser.** On the site, open the sync button in the header, choose
   **Link Telegram**, press Start in Telegram, and watch the page switch to
   synced mode. The carpark you saved in step 4 should be starred on the site.
7. **Merge the other way.** Star a different carpark on the site and send
   `/fav` again. Both should be listed.
8. **Backup codes.** On the site choose **Generate backup codes**. Approve the
   request in Telegram. The codes should appear on the page and not in the
   chat.
9. **Recover.** Open a private window, go to the site, choose **Restore** and
   enter one of the codes. Your favourites should come back, and the bot
   should warn you that a code was used.
10. **Survive a restart.** Run `./run.sh restart`, then press a button on an
    older message. It should still work.

---

## Common problems

**`Configuration error: TELEGRAM_API_ID is not set`.** The `.env` is missing
or in the wrong directory. It goes next to `bot.py`.

**`The sync service rejected that request`.** Almost always the anon key in
place of the service role key, or the migration not having been run. Check
the Supabase table editor for the `sgcarpark_` tables.

**The site says linking timed out.** The token lasts fifteen minutes and works
once. Confirm the bot is running and that both sides use the same Supabase
project.

**The bot cannot message you.** Telegram only allows a bot to message someone
who has started a chat with it. Press Start once.

**Two bots answering at once.** Only one process may hold a bot token. Check
for a stray tmux session with `tmux ls`.

**Changed the username.** Update `BOT_USERNAME` in `.env` and
`TELEGRAM_BOT_USERNAME` in Vercel, then restart and redeploy. Links minted
with the old username stop working.
