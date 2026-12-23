# SG Car Parking Finder 🅿️

Real time Singapore carpark availability, on the web and in Telegram, with
one list of saved carparks shared between them.

**Live at [sgcars.uwuapps.org](https://sgcars.uwuapps.org)**
· **Bot at [@uwusgcarpark_bot](https://t.me/uwusgcarpark_bot)**

Availability comes from [LTA DataMall](https://datamall.lta.gov.sg) and
refreshes every minute. HDB carparks are island wide. LTA and URA carparks
cover Orchard, Marina, HarbourFront and Jurong Lake District.

---

## What is in here

| Directory | What it is |
| --- | --- |
| [`main-site/`](main-site/) | The web app. Static PWA plus serverless functions on Vercel. |
| [`main-site/migrations/`](main-site/migrations/) | Supabase schema for the favourites sync. |
| [`docs/`](docs/) | [liquid-glass-spec.md](docs/liquid-glass-spec.md), how the liquid glass works. |
| [`telegram-bot/`](telegram-bot/) | The Telegram bot. Python and Telethon, running on a VPS. |

Each part has its own README. The bot also has a
[setup guide](telegram-bot/SETUP.md) covering BotFather, Supabase and the
first run.

---

## The web app

The header, dialogs and detail sheet are liquid glass, with a High and Low graphics
setting in the theme window.

A vanilla JavaScript progressive web app with no build step. Open the files
and they run.

- Nearest carparks from your GPS position, or from any address you search
- Interactive map with clustered, colour coded pins
- Filters for area, lot type, agency and availability
- Save carparks and filter to just those
- Navigate with a choice of Google Maps or Waze
- Seven brand colours, light and dark
- Installable on iOS and Android, and usable offline for what it has cached

Availability is proxied through `/api/carparks` and address search through
`/api/geocode`, so the LTA key stays on the server.

## The Telegram bot

Everything the site does for a single carpark, without leaving a chat.

- Send a carpark code, a building name or a road name to look it up
- Share a location to get the closest carparks
- Favourite, Navigate and Alert buttons on every result
- Alerts that message you when a saved carpark frees up
- Favourites shared with the web app on every linked device

## How the two connect

There are no accounts, no passwords and no user table. A browser generates a
random session id for itself, favourites belong to a Telegram user id, and
linking simply ties the two together.

```text
Browser                       Supabase                    Bot on the VPS
   |                             |                             |
   |-- Link Telegram ----------->|                             |
   |   token + local favourites  |                             |
   |                             |                             |
   |-- opens t.me/...?start=<token> ------------------------->  |
   |                             |<-- spends the token --------|
   |                             |<-- merges both lists -------|
   |-- polls link status ------->|                             |
   |   now synced                |                             |
```

- **Merging never duplicates.** The two lists are combined on carpark id and
  lot type, so nothing is lost and nothing is doubled. Merging happens when a
  browser joins a list. After that the server is the authority, so a removal
  on one device sticks on all of them.
- **One Telegram account, many browsers.** A phone, a laptop and a tablet can
  all share one list.
- **Unlinked browsers stay local.** Until a browser is linked, its favourites
  live in local storage and never reach the server.
- **Backup codes are the way back in.** If Telegram is out of reach, a code
  reattaches a browser to its favourites. Codes are only ever generated after
  you approve the request in Telegram, and they unlock nothing else.

The bot never accepts inbound connections. It polls Supabase for anything the
website needs it to do, so the VPS needs no open port, no domain and no
certificate.

---

## Running it yourself

**The web app.** Deploy `main-site/` to Vercel. Set `LTA_ACCOUNT_KEY`, and for
sync also `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` and
`TELEGRAM_BOT_USERNAME`. Without the Supabase variables everything still
works, favourites simply stay on the device.

**The database.** Run
[`main-site/migrations/0001_sgcarpark_telegram_sync.sql`](main-site/migrations/0001_sgcarpark_telegram_sync.sql)
in the Supabase SQL editor.

**The bot.** Follow [`telegram-bot/SETUP.md`](telegram-bot/SETUP.md).

---

## Data and privacy

- Your location is used in the browser to sort carparks by distance. It is
  never sent to the server or stored.
- A linked account stores a Telegram user id, a random session id per browser
  and the carpark ids you saved. Nothing else.
- Unlinking removes the session. You choose whether the saved carparks go
  with it.

---

## Contributing

Issues and pull requests are welcome. Please read the
[Code of Conduct](CODE_OF_CONDUCT.md) first.

## Licence

[MIT](LICENSE). Made with 💚 by Augy.
