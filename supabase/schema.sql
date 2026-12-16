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

-- 7. Manual edit log (December 2026): who changed what on the drug pages, with the old and new value.
--    Run this whole file again in the SQL Editor; it only adds what is missing.
--    The log is written by the database itself (triggers below), so every change is recorded however it
--    was made: on the website, or directly in the Supabase dashboard / SQL editor (shown as "database").
--    Nobody can change or delete log rows from the website, and only editors can read it.
create table if not exists public.edit_log (
  id         bigint generated always as identity primary key,
  at         timestamptz not null default now(),
  editor     text        not null,
  source     text        not null default 'website',   -- website | database
  action     text        not null,   -- edit | remove | reset | hide | restore | verify | needs_fix | clear_check | add | change | delete
  drug_id    text        not null,
  field      text        not null default '',          -- profile field, check:<…>, hide:<…>, or the item kind
  item_kind  text,
  item_id    bigint,
  before     jsonb,
  after      jsonb,
  note       text
);
create index if not exists edit_log_at_idx on public.edit_log (at desc);
create index if not exists edit_log_drug_idx on public.edit_log (drug_id, at desc);
alter table public.edit_log enable row level security;
drop policy if exists "editors read log" on public.edit_log;
create policy "editors read log" on public.edit_log for select to authenticated using (public.is_editor());
revoke all on public.edit_log from anon, authenticated;
grant select on public.edit_log to authenticated;

-- What kind of change a drug_edits row is.
create or replace function public.edit_action(f text, v jsonb) returns text language sql immutable as $$
  select case
    when f like 'check:%' then case when v is null or v = 'null'::jsonb then 'clear_check'
                                    when v ->> 'status' = 'verified' then 'verify' else 'needs_fix' end
    when f like 'hide:%'  then case when v = 'true'::jsonb then 'hide' else 'restore' end
    when v is null or v = 'null'::jsonb then 'reset'
    when v = '{"removed": true}'::jsonb then 'remove'
    else 'edit' end;
$$;

create or replace function public.log_drug_edit() returns trigger
  language plpgsql security definer set search_path = public as $$
declare
  who  text := nullif(auth.jwt() ->> 'email', '');
  src  text := case when nullif(auth.jwt() ->> 'email', '') is null then 'database' else 'website' end;
  prev jsonb;
begin
  who := coalesce(who, 'Supabase dashboard (' || current_user || ')');
  if tg_op = 'INSERT' then
    select e.value into prev from drug_edits e
      where e.drug_id = new.drug_id and e.field = new.field and e.id < new.id order by e.id desc limit 1;
    insert into edit_log (at, editor, source, action, drug_id, field, before, after, note)
      values (new.created_at, who, src, edit_action(new.field, new.value), new.drug_id, new.field, prev, new.value, new.note);
    return new;
  elsif tg_op = 'UPDATE' then
    insert into edit_log (editor, source, action, drug_id, field, before, after, note)
      values (who, src, 'change', new.drug_id, new.field, old.value, new.value, 'Saved edit changed directly in the database');
    return new;
  else
    insert into edit_log (editor, source, action, drug_id, field, before, after, note)
      values (who, src, 'delete', old.drug_id, old.field, old.value, null, 'Saved edit deleted directly in the database');
    return old;
  end if;
end $$;

create or replace function public.log_drug_item() returns trigger
  language plpgsql security definer set search_path = public as $$
declare
  who text := nullif(auth.jwt() ->> 'email', '');
  src text := case when nullif(auth.jwt() ->> 'email', '') is null then 'database' else 'website' end;
begin
  who := coalesce(who, 'Supabase dashboard (' || current_user || ')');
  if tg_op = 'INSERT' then
    insert into edit_log (at, editor, source, action, drug_id, field, item_kind, item_id, after)
      values (new.created_at, who, src, 'add', new.drug_id, new.kind, new.kind, new.id, new.data);
    return new;
  elsif tg_op = 'UPDATE' then
    if new.hidden is distinct from old.hidden then
      insert into edit_log (editor, source, action, drug_id, field, item_kind, item_id, before, after)
        values (who, src, case when new.hidden then 'hide' else 'restore' end, new.drug_id, new.kind, new.kind, new.id, new.data, new.data);
    end if;
    if new.data is distinct from old.data or new.drug_id is distinct from old.drug_id or new.kind is distinct from old.kind then
      insert into edit_log (editor, source, action, drug_id, field, item_kind, item_id, before, after)
        values (who, src, 'change', new.drug_id, new.kind, new.kind, new.id, old.data, new.data);
    end if;
    return new;
  else
    insert into edit_log (editor, source, action, drug_id, field, item_kind, item_id, before, note)
      values (who, src, 'delete', old.drug_id, old.kind, old.kind, old.id, old.data, 'Item deleted directly in the database');
    return old;
  end if;
end $$;

drop trigger if exists drug_edits_log on public.drug_edits;
create trigger drug_edits_log after insert or update or delete on public.drug_edits
  for each row execute function public.log_drug_edit();
drop trigger if exists drug_items_log on public.drug_items;
create trigger drug_items_log after insert or update or delete on public.drug_items
  for each row execute function public.log_drug_item();

-- Fill the log once with the edits made before it existed. Field edits keep their editor and the
-- previous value; for items hidden earlier, who hid them was not recorded.
do $$
begin
  if not exists (select 1 from public.edit_log) then
    insert into public.edit_log (at, editor, source, action, drug_id, field, before, after, note)
      select created_at, editor, 'website', public.edit_action(field, value), drug_id, field,
             lag(value) over (partition by drug_id, field order by id), value, note
        from public.drug_edits;
    insert into public.edit_log (at, editor, source, action, drug_id, field, item_kind, item_id, after)
      select created_at, editor, 'website', 'add', drug_id, kind, kind, id, data from public.drug_items;
    insert into public.edit_log (at, editor, source, action, drug_id, field, item_kind, item_id, before, after, note)
      select updated_at, 'not recorded (before the edit log)', 'website', 'hide', drug_id, kind, kind, id, data, data,
             'Hidden before the edit log started'
        from public.drug_items where hidden;
  end if;
end $$;

-- 8. Manual sync (December 2026): who started a sync from the website, and for which agents.
--    Run this whole file again in the SQL Editor; it only adds what is missing.
--    Rows are added by the "run-sync" Edge Function on behalf of the signed-in editor; nobody can
--    change or delete them from the website.
create table if not exists public.sync_requests (
  id      bigint generated always as identity primary key,
  at      timestamptz not null default now(),
  email   text        not null default (auth.jwt() ->> 'email'),
  agents  text        not null   -- 'all' or a comma-separated list, e.g. 'ctis,news'
);
alter table public.sync_requests enable row level security;
drop policy if exists "editors read sync requests" on public.sync_requests;
create policy "editors read sync requests" on public.sync_requests for select to authenticated using (public.is_editor());
drop policy if exists "editors add sync requests" on public.sync_requests;
create policy "editors add sync requests" on public.sync_requests for insert to authenticated
  with check (public.is_editor() and email = auth.jwt() ->> 'email');
grant select, insert on public.sync_requests to authenticated;
