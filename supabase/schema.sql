-- Fertility Trials Tracker: on-site editing for drug profiles.
-- Run once in Supabase: Dashboard → SQL Editor → New query → paste → Run.
--
-- Everyone can READ edits (the public website shows them).
-- Only signed-in editors can WRITE. Accounts are created by you in
-- Authentication → Users → "Add user"; turn OFF "Allow new users to sign up"
-- (Authentication → Sign In / Providers) so nobody can create their own account.

-- 1. Field edits: one row per change, never overwritten (this is the edit history).
--    field examples: regulatory_status, patents, phase, brand_name, summary,
--    classification (drug | supplement | not_drug | not_fertility),
--    hide:<item key> (hide:trial:NCT…, hide:news:<id>, hide:up:<key>),
--    check:<field or section:name> = {status: verified | needs_fix, note}  (cross-checks),
--    value {"removed": true} = the editor deleted the field
create table if not exists public.drug_edits (
  id          bigint generated always as identity primary key,
  drug_id     text        not null,
  field       text        not null,
  value       jsonb,                       -- null clears the field (falls back to research/automatic value)
  note        text,
  editor      text        not null default coalesce(auth.jwt() ->> 'email', 'unknown'),
  created_at  timestamptz not null default now()
);
create index if not exists drug_edits_drug_idx on public.drug_edits (drug_id, field, created_at desc);

-- 2. Items added on the site: milestones and efficacy/safety results.
create table if not exists public.drug_items (
  id          bigint generated always as identity primary key,
  drug_id     text        not null,
  kind        text        not null check (kind in ('milestone', 'result', 'trial', 'news', 'upcoming')),
  data        jsonb       not null,
  hidden      boolean     not null default false,
  editor      text        not null default coalesce(auth.jwt() ->> 'email', 'unknown'),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
create index if not exists drug_items_drug_idx on public.drug_items (drug_id, kind);

-- 3. Row-level security
alter table public.drug_edits enable row level security;
alter table public.drug_items enable row level security;

drop policy if exists "public read edits" on public.drug_edits;
create policy "public read edits" on public.drug_edits for select using (true);
drop policy if exists "editors add edits" on public.drug_edits;
create policy "editors add edits" on public.drug_edits for insert to authenticated
  with check (editor = coalesce(auth.jwt() ->> 'email', 'unknown'));
-- No update/delete policy on drug_edits: history cannot be rewritten from the website.

drop policy if exists "public read items" on public.drug_items;
create policy "public read items" on public.drug_items for select using (true);
drop policy if exists "editors add items" on public.drug_items;
create policy "editors add items" on public.drug_items for insert to authenticated
  with check (editor = coalesce(auth.jwt() ->> 'email', 'unknown'));
drop policy if exists "editors update items" on public.drug_items;
create policy "editors update items" on public.drug_items for update to authenticated using (true) with check (true);

-- 4. Upgrade for an existing database (safe to run more than once): lets editors add
--    trials, news and upcoming events, not only milestones and results.
alter table public.drug_items drop constraint if exists drug_items_kind_check;
alter table public.drug_items add constraint drug_items_kind_check
  check (kind in ('milestone', 'result', 'trial', 'news', 'upcoming'));

-- 5. Data API access, written out so the schema works whether or not the project grants
--    API access to new tables automatically. Row-level security above still decides what
--    each role may do; these grants only make the tables reachable.
grant usage on schema public to anon, authenticated;
grant select on public.drug_edits, public.drug_items to anon, authenticated;
grant insert on public.drug_edits, public.drug_items to authenticated;
grant update (hidden, updated_at) on public.drug_items to authenticated;

-- 6. Phase 1 (December 2026): editors list, follows and the weekly digest.
--    Run this whole file again in the SQL Editor; it only adds what is missing.

-- Who may change drug profiles. Everyone who already has an account becomes an editor once;
-- accounts you create later for clients can follow items but cannot edit until you add them here:
--   insert into public.editors (email) values ('name@example.com');
create table if not exists public.editors (
  email      text primary key,
  added_at   timestamptz not null default now()
);
insert into public.editors (email)
  select lower(email) from auth.users where email is not null
  on conflict do nothing;
alter table public.editors enable row level security;
drop policy if exists "see own editor row" on public.editors;
create policy "see own editor row" on public.editors for select to authenticated
  using (email = lower(auth.jwt() ->> 'email'));
grant select on public.editors to authenticated;

create or replace function public.is_editor() returns boolean
  language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.editors where email = lower(auth.jwt() ->> 'email'));
$$;

drop policy if exists "editors add edits" on public.drug_edits;
create policy "editors add edits" on public.drug_edits for insert to authenticated
  with check (public.is_editor() and editor = auth.jwt() ->> 'email');
drop policy if exists "editors add items" on public.drug_items;
create policy "editors add items" on public.drug_items for insert to authenticated
  with check (public.is_editor() and editor = auth.jwt() ->> 'email');
drop policy if exists "editors update items" on public.drug_items;
create policy "editors update items" on public.drug_items for update to authenticated
  using (public.is_editor()) with check (public.is_editor());

-- What each signed-in user follows (trial, drug, company or a saved search); the weekly digest reads it.
create table if not exists public.follows (
  id          bigint generated always as identity primary key,
  user_id     uuid        not null default auth.uid() references auth.users (id) on delete cascade,
  email       text        not null default (auth.jwt() ->> 'email'),
  kind        text        not null check (kind in ('trial', 'drug', 'company', 'search')),
  target      text        not null,
  label       text        not null default '',
  created_at  timestamptz not null default now(),
  unique (user_id, kind, target)
);
alter table public.follows enable row level security;
drop policy if exists "own follows read" on public.follows;
create policy "own follows read" on public.follows for select to authenticated using (user_id = auth.uid());
drop policy if exists "own follows add" on public.follows;
create policy "own follows add" on public.follows for insert to authenticated with check (user_id = auth.uid());
drop policy if exists "own follows remove" on public.follows;
create policy "own follows remove" on public.follows for delete to authenticated using (user_id = auth.uid());
grant select, insert, delete on public.follows to authenticated;
