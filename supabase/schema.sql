-- schema.sql - Supabase tables for the smart lock.
-- Paste the whole file into Supabase: SQL Editor -> New query -> Run.
--
-- How it fits together:
--   authorized_cards : the UIDs that may open the lock. Nobody can read this table with the public key,
--                      so the list of valid cards can't be downloaded from the web page.
--   scans            : one row per card tap, with authorized = true/false. The web page reads this table and
--                      gets new rows live (Supabase Realtime), so it shows each tap as it happens.
--   check_card(uid)  : the only way in. The Pi (and the web page's test box) calls it with a UID; it looks the
--                      UID up, writes the result to scans, and returns true or false.

-- ---------- Cards allowed to open the lock ----------
create table if not exists public.authorized_cards (
  card_uid   text primary key check (card_uid ~ '^[0-9A-F]+$'),  -- uppercase hex, as rc522.py prints it
  active     boolean not null default true,                       -- set to false to block a card without deleting it
  created_at timestamptz not null default now()
);

-- ---------- Log of every tap ----------
create table if not exists public.scans (
  id         bigint generated always as identity primary key,
  card_uid   text not null,
  authorized boolean not null,
  scanned_at timestamptz not null default now()
);

-- ---------- Row Level Security ----------
-- RLS on with no policy = the public (anon/publishable) key can't read or change the table at all
alter table public.authorized_cards enable row level security;
alter table public.scans enable row level security;

-- The web page may read the tap log (UIDs and yes/no only). It can't write to it directly
drop policy if exists "Public can read scans" on public.scans;
create policy "Public can read scans" on public.scans
  for select to anon, authenticated using (true);

-- ---------- The check ----------
-- security definer: runs with the table owner's rights, so it can read authorized_cards even though the caller can't
create or replace function public.check_card(p_uid text)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
declare
  uid text := upper(trim(p_uid));
  ok  boolean;
begin
  select exists (
    select 1 from authorized_cards where card_uid = uid and active
  ) into ok;

  insert into scans (card_uid, authorized) values (uid, ok);
  return ok;
end;
$$;

revoke all on function public.check_card(text) from public;
grant execute on function public.check_card(text) to anon, authenticated;

-- ---------- Live updates for the web page ----------
-- (If this line errors with "already member of publication", the table is already enabled: ignore it)
alter publication supabase_realtime add table public.scans;

-- ---------- The card ----------
insert into public.authorized_cards (card_uid) values ('AC6E3234')
on conflict (card_uid) do nothing;

-- Useful later:
--   add a card    : insert into authorized_cards (card_uid) values ('XXXXXXXX');
--   block a card  : update authorized_cards set active = false where card_uid = 'XXXXXXXX';
--   test the check: select check_card('AC6E3234');   -- true
