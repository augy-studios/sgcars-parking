# SG Car Parking Finder 🅿️

Real-time Singapore carpark availability finder at your fingertips!

Live at [sgcars.uwuapps.org](https://sgcars.uwuapps.org). Part of
[this repository](../README.md), alongside the
[Telegram bot](../telegram-bot/README.md) it syncs with.

---

## Features

- 📍 GPS-based nearest carpark discovery
- 🗺️ Interactive map (OpenStreetMap + Leaflet) with colour-coded pins & clustering
- 🔍 Address/area search with geocoding
- 🏷️ Quick filter chips for LTA areas (Orchard, Marina, HarbourFront, Jurong Lake)
- 🚗 Lot type filters: Cars / Motorcycles / Heavy Vehicles
- 🏢 Agency filters: HDB / LTA / URA
- ⭐ Save carparks and filter down to just the saved ones
- 🔗 Optional Telegram sync so favourites follow you across devices
- 🧭 Navigate button with a choice of Google Maps or Citymapper
- ♻️ Auto-refresh every 60 seconds, immediate refresh on tab return
- 🎨 7 theme options via theme picker
- 📱 PWA installable on iOS and Android

---

## Coverage Notes

- **HDB** carparks: island-wide
- **LTA** carparks: Orchard, Marina, HarbourFront, Jurong Lake District only
- **URA** carparks: selected developments

Availability data updates every **1 minute** per LTA DataMall spec.

---

## Favourites and sync

Saved carparks live in `localStorage` and stay on the device. There is no
account and nothing is uploaded.

Link a browser to Telegram from the sync button in the header and the list
moves to the server instead, shared with the bot and with every other browser
you link. Linking merges both lists without duplicating anything. Unlinking
hands the list back to the device.

Once linked, the server is the authority. Merging happens only when a browser
joins a list, at linking time or through a backup code, so removing a carpark
on one device removes it everywhere rather than being pushed back by another
device that still had it cached. A save or removal that cannot reach the
server is queued and retried, so a tap made with no signal is not lost.

If Telegram is ever out of reach, a backup code reattaches a browser to its
favourites. Codes are generated only after the request is approved in
Telegram, and are shown once, on the page that asked.

---

## Liquid glass

The header, the search suggestions, the dialogs and the carpark detail sheet are
liquid glass, to `docs/liquid-glass-spec.md` at the repo root: they bend the page
behind them in Chromium, and are frosted with lit edges elsewhere. The search box,
filters and cards are content, so they stay plain. `js/glass-page.js`, `js/glass-blobs.js` and
`liquid-glass.css` are copied from the spec unchanged; `js/glass.js` says what is
glass here. Graphics Low in the theme window brings back the plain frosted glass.

---

## Layout

| Path | What it is |
| --- | --- |
| `index.html`, `style.css` | Markup and styles, no build step |
| `script.js` | Carpark list, filters, detail sheet |
| `map.js` | Leaflet map and clustering |
| `js/theme.js` | Colour themes and light or dark mode |
| `js/favourites.js` | The favourites store, local or synced |
| `js/link.js` | The Telegram sync panel |
| `js/icons.js`, `js/ui.js` | Inline icons and modal helpers |
| `liquid-glass.css`, `js/glass.js`, `js/glass-page.js`, `js/glass-blobs.js` | Liquid glass |
| `sw.js` | Service worker. Sync endpoints are never cached |
| `api/` | Vercel serverless functions |
| `migrations/` | Supabase schema for sync |

## Environment variables

| Variable | Needed for |
| --- | --- |
| `LTA_ACCOUNT_KEY` | Carpark availability, always required |
| `SUPABASE_URL` | Telegram sync |
| `SUPABASE_SERVICE_KEY` | Telegram sync, service role key, server side only |
| `TELEGRAM_BOT_USERNAME` | The deep link, defaults to `uwusgcarpark_bot` |

Without the Supabase variables the app still works in full. Favourites simply
stay on the device and the sync panel reports that sync is unavailable.
