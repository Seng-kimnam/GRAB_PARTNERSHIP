-- Organizers can also send proposals from Facebook Messenger and email (D-66).
-- Run once, after 003_fact_check.sql. Then never edit it. Test it on a test database first.
begin;

-- where the organizer talks to us. Telegram organizers keep tg_chat_id as before
alter table public.organizers alter column tg_chat_id drop not null;
alter table public.organizers add column channel text not null default 'telegram' check (channel in ('telegram','messenger','email'));
-- the Messenger id of this person for our page (Facebook calls it a PSID)
alter table public.organizers add column fb_psid text unique;
-- saved in lower case, so the same address always finds the same organizer
alter table public.organizers add column email text unique check (email = lower(email));
alter table public.organizers add constraint organizer_has_address check (
  (channel = 'telegram' and tg_chat_id is not null)
  or (channel = 'messenger' and fb_psid is not null)
  or (channel = 'email' and email is not null));

-- Messenger and email can send the same message twice. This stops the second one, like telegram_updates
create table public.channel_updates (
  channel text not null check (channel in ('messenger','email')),
  external_id text not null,        -- the Messenger message id, or the email Message-ID
  received_at timestamptz not null default now(),
  primary key (channel, external_id)
);
alter table public.channel_updates enable row level security;
revoke all on public.channel_updates from anon, authenticated;
grant select, insert, update, delete on public.channel_updates to service_role;

-- Confirm for Messenger and email. The same as confirm_draft, but it checks the organizer id, because
-- these organizers have no Telegram chat. The backend finds the organizer from the Messenger id or email first
create function public.confirm_channel_draft(p_draft uuid, p_organizer uuid) returns uuid
language plpgsql set search_path = '' as $$
declare d public.drafts; g public.organizers; f jsonb; r uuid; low numeric;
begin
  select x.* into d from public.drafts x join public.organizers o on o.id = x.organizer_id
    where x.id = p_draft and o.id = p_organizer and o.channel in ('messenger','email') for update of x;
  if not found then raise exception 'not_found'; end if;
  if d.status <> 'open' then raise exception 'already_changed'; end if;
  if cardinality(d.missing) > 0 or exists (select 1 from jsonb_array_elements(coalesce(d.fields->'packages','[]')) x where x->>'amount' is null) then raise exception 'details_missing'; end if;
  select * into g from public.organizers where id = d.organizer_id;
  f := d.fields;
  if (f->>'event_date')::date <= (now() at time zone 'Asia/Phnom_Penh')::date then raise exception 'date_has_passed'; end if;
  select min((x->>'amount')::numeric) into low from jsonb_array_elements(coalesce(f->'packages','[]')) x;
  insert into public.requests(organizer_id, file_id, contact_name, org_name, phone, name, event_type, city, event_date, venue, people, support_amount, support_note)
    values (g.id, d.file_id, g.contact_name, g.org_name, g.phone, f->>'name', f->>'event_type', f->>'city', (f->>'event_date')::date, f->>'venue', (f->>'people')::int,
      coalesce(low, (f->>'support_amount')::numeric), coalesce(nullif(f->>'support_note',''), case when low is null then '' else 'Packages' end)) returning id into r;
  insert into public.request_packages(request_id, position, name, amount, includes)
    select r, n, x->>'name', (x->>'amount')::numeric, coalesce(x->>'includes','') from jsonb_array_elements(coalesce(f->'packages','[]')) with ordinality t(x, n);
  update public.drafts set status = 'confirmed', updated_at = now() where id = d.id;
  perform public.move_request(r, 'submitted', 'submitted', 'organizer');
  insert into public.processing_jobs(kind, unique_key, input) values ('score_request', 'score:' || r, jsonb_build_object('request_id', r));
  return r;
end $$;
revoke execute on function public.confirm_channel_draft(uuid, uuid) from public, anon, authenticated;
grant execute on function public.confirm_channel_draft(uuid, uuid) to service_role;

commit;
