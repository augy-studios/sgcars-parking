-- SG Car Parking Finder: Telegram favourites sync
--
-- Run this once in the Supabase SQL editor, or with the Supabase CLI.
-- Every table is reached only with the service role key, from the Vercel
-- functions in main-site/api and from the bot in telegram-bot. Row level
-- security is switched on with no policies attached, which denies the anon
-- and authenticated keys outright. Do not add policies unless you also mean
-- to expose these rows to the browser.

create extension if not exists pgcrypto;

-- ── link tokens ─────────────────────────────────────────────────────────────
-- Issued by the website, spent once when the user opens the deep link.
-- pending_favourites carries whatever was in that browser's local storage so
-- the bot can merge it at the moment of linking.
create table if not exists public.sgcarpark_link_tokens (
    token               text primary key,
    session_id          text        not null,
    label               text,
    pending_favourites  jsonb       not null default '[]'::jsonb,
    created_at          timestamptz not null default now(),
    expires_at          timestamptz not null,
    consumed_at         timestamptz,
    telegram_user_id    bigint
);

create index if not exists sgcarpark_link_tokens_session_idx
    on public.sgcarpark_link_tokens (session_id);
create index if not exists sgcarpark_link_tokens_expiry_idx
    on public.sgcarpark_link_tokens (expires_at);

-- ── linked browser sessions ─────────────────────────────────────────────────
-- One Telegram account may hold many sessions, which is how a phone, a
-- laptop and a tablet all see the same favourites.
create table if not exists public.sgcarpark_links (
    session_id        text primary key,
    telegram_user_id  bigint      not null,
    label             text,
    linked_at         timestamptz not null default now(),
    last_seen_at      timestamptz not null default now()
);

create index if not exists sgcarpark_links_user_idx
    on public.sgcarpark_links (telegram_user_id);

-- ── favourites ──────────────────────────────────────────────────────────────
-- Owned by the Telegram account. An unlinked browser keeps its favourites in
-- local storage and never appears here.
create table if not exists public.sgcarpark_favourites (
    id                uuid primary key default gen_random_uuid(),
    telegram_user_id  bigint      not null,
    carpark_id        text        not null,
    lot_type          text        not null default 'C',
    agency            text,
    development       text,
    created_at        timestamptz not null default now(),
    constraint sgcarpark_favourites_unique
        unique (telegram_user_id, carpark_id, lot_type)
);

create index if not exists sgcarpark_favourites_user_idx
    on public.sgcarpark_favourites (telegram_user_id);

-- ── backup codes ────────────────────────────────────────────────────────────
-- Recovery for the favourites link when Telegram is out of reach. The
-- selector is public and indexed so a lookup is a single row read. The
-- verifier is a PBKDF2 hash, generated in telegram-bot/codes.py and checked
-- in main-site/api/_codes.js.
create table if not exists public.sgcarpark_backup_codes (
    id                uuid primary key default gen_random_uuid(),
    telegram_user_id  bigint      not null,
    selector          text        not null unique,
    verifier_hash     text        not null,
    created_at        timestamptz not null default now(),
    used_at           timestamptz,
    used_by_session   text
);

create index if not exists sgcarpark_backup_codes_user_idx
    on public.sgcarpark_backup_codes (telegram_user_id);

-- ── backup code approval requests ───────────────────────────────────────────
-- The website asks, the bot asks the human, and only then are codes made.
-- The plaintext codes sit in the codes column for a few minutes so the page
-- that asked can display them once, then they are wiped.
create table if not exists public.sgcarpark_backup_requests (
    id                uuid primary key default gen_random_uuid(),
    session_id        text        not null,
    telegram_user_id  bigint      not null,
    status            text        not null default 'pending',
    codes             jsonb,
    created_at        timestamptz not null default now(),
    expires_at        timestamptz not null,
    notified_at       timestamptz,
    resolved_at       timestamptz,
    codes_expire_at   timestamptz,
    constraint sgcarpark_backup_requests_status_check
        check (status in ('pending', 'approved', 'denied', 'expired', 'delivered'))
);

create index if not exists sgcarpark_backup_requests_pending_idx
    on public.sgcarpark_backup_requests (status, notified_at);
create index if not exists sgcarpark_backup_requests_user_idx
    on public.sgcarpark_backup_requests (telegram_user_id);

-- ── recovery attempts ───────────────────────────────────────────────────────
-- Rate limiting for backup code entry on the website.
create table if not exists public.sgcarpark_recovery_attempts (
    id           uuid primary key default gen_random_uuid(),
    session_id   text        not null,
    selector     text,
    success      boolean     not null default false,
    attempted_at timestamptz not null default now()
);

create index if not exists sgcarpark_recovery_attempts_session_idx
    on public.sgcarpark_recovery_attempts (session_id, attempted_at);

-- ── outbound notifications ──────────────────────────────────────────────────
-- The website drops a row here and the bot delivers it as a message. This
-- keeps the VPS free of any inbound port.
create table if not exists public.sgcarpark_bot_notifications (
    id                uuid primary key default gen_random_uuid(),
    telegram_user_id  bigint      not null,
    kind              text        not null,
    payload           jsonb       not null default '{}'::jsonb,
    created_at        timestamptz not null default now(),
    delivered_at      timestamptz
);

create index if not exists sgcarpark_bot_notifications_pending_idx
    on public.sgcarpark_bot_notifications (delivered_at, created_at);

-- ── lock everything to the service role ─────────────────────────────────────
alter table public.sgcarpark_link_tokens        enable row level security;
alter table public.sgcarpark_links              enable row level security;
alter table public.sgcarpark_favourites         enable row level security;
alter table public.sgcarpark_backup_codes       enable row level security;
alter table public.sgcarpark_backup_requests    enable row level security;
alter table public.sgcarpark_recovery_attempts  enable row level security;
alter table public.sgcarpark_bot_notifications  enable row level security;

revoke all on public.sgcarpark_link_tokens       from anon, authenticated;
revoke all on public.sgcarpark_links             from anon, authenticated;
revoke all on public.sgcarpark_favourites        from anon, authenticated;
revoke all on public.sgcarpark_backup_codes      from anon, authenticated;
revoke all on public.sgcarpark_backup_requests   from anon, authenticated;
revoke all on public.sgcarpark_recovery_attempts from anon, authenticated;
revoke all on public.sgcarpark_bot_notifications from anon, authenticated;
