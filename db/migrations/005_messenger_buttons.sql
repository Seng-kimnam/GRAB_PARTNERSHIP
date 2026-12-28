-- Messenger organizers can tap the same buttons as Telegram organizers (D-69). Run once, after 004_channels.sql.
-- Then never edit it. Test it on a test database first.
begin;

-- the name Facebook shows for this person. Staff see it in the chat until the person tells us their contact name
alter table public.organizers add column if not exists channel_name text;

-- These six are the same as in 001_init.sql, with one change: p_organizer. Telegram still sends only p_chat.
-- Messenger organizers have no Telegram chat, so the backend sends p_chat null and their organizer id.
drop function public.accept_offer(uuid, bigint);
drop function public.decline_offer(uuid, bigint);
drop function public.counter_offer(uuid, bigint, numeric, text);
drop function public.answer_info(bigint, bigint, text);
drop function public.still_interested(uuid, bigint);
drop function public.my_open_offer(uuid, bigint);

create function public.my_open_offer(p_offer uuid, p_chat bigint, p_organizer uuid default null) returns public.offers
language plpgsql set search_path = '' as $$
declare o public.offers;
begin
  perform public.lock_budget();
  select f.* into o from public.offers f join public.requests r on r.id = f.request_id join public.organizers g on g.id = r.organizer_id
    where f.id = p_offer and (g.tg_chat_id = p_chat or (p_chat is null and g.id = p_organizer)) for update of f, r;
  if not found then raise exception 'not_found'; end if;
  if o.status <> 'open' or o.ends_at < now() then raise exception 'offer_closed'; end if;
  return o;
end $$;

create function public.accept_offer(p_offer uuid, p_chat bigint, p_organizer uuid default null) returns numeric
language plpgsql set search_path = '' as $$
declare o public.offers := public.my_open_offer(p_offer, p_chat, p_organizer);
begin
  if o.amount > public.budget_left(o.request_id) then raise exception 'over_budget'; end if;
  update public.offers set status = 'accepted', answered_at = now() where id = o.id;
  update public.requests set agreed_amount = o.amount, agreed_includes = o.includes, approved_at = now() where id = o.request_id;
  perform public.move_request(o.request_id, 'approved', 'offer_accepted', 'organizer', null, o.amount, o.includes, o.id);
  return o.amount;
end $$;

create function public.decline_offer(p_offer uuid, p_chat bigint, p_organizer uuid default null) returns void
language plpgsql set search_path = '' as $$
declare o public.offers := public.my_open_offer(p_offer, p_chat, p_organizer);
begin
  update public.offers set status = 'declined', answered_at = now() where id = o.id;
  perform public.move_request(o.request_id, 'declined', 'offer_declined', 'organizer', null, null, null, o.id);
end $$;

create function public.counter_offer(p_offer uuid, p_chat bigint, p_amount numeric, p_includes text, p_organizer uuid default null) returns void
language plpgsql set search_path = '' as $$
declare o public.offers := public.my_open_offer(p_offer, p_chat, p_organizer); inc text := btrim(coalesce(p_includes,''));
begin
  if p_amount is null or p_amount < 0 or inc = '' then raise exception 'counter_not_complete'; end if;
  update public.offers set status = 'countered', counter_amount = p_amount, counter_includes = inc, answered_at = now() where id = o.id;
  insert into public.messages(organizer_id, request_id, offer_id, sender, kind, body, needs_reply)
    select organizer_id, id, o.id, 'organizer', 'counter_offer', case when p_amount = 0 then 'No money' else '$' || to_char(p_amount, 'FM999,999,990') end || ', ' || inc, true from public.requests where id = o.request_id;
  perform public.move_request(o.request_id, 'in_discussion', 'offer_countered', 'organizer', null, p_amount, inc, o.id);
end $$;

create function public.answer_info(p_info bigint, p_chat bigint, p_text text, p_organizer uuid default null) returns void
language plpgsql set search_path = '' as $$
declare i public.info_requests; r public.requests; m bigint;
begin
  select x.* into i from public.info_requests x join public.requests q on q.id = x.request_id join public.organizers g on g.id = q.organizer_id
    where x.id = p_info and (g.tg_chat_id = p_chat or (p_chat is null and g.id = p_organizer)) for update of x, q;
  if not found then raise exception 'not_found'; end if;
  select * into r from public.requests where id = i.request_id;
  if i.answered_at is not null or r.status in ('approved','declined','closed') then raise exception 'already_changed'; end if;
  insert into public.messages(organizer_id, request_id, sender, kind, body, needs_reply) values (r.organizer_id, r.id, 'organizer', 'info_answer', p_text, true) returning id into m;
  update public.info_requests set answered_at = now(), answer_id = m where id = i.id;
  perform public.move_request(r.id, case when r.status = 'info' and not exists (select 1 from public.info_requests where request_id = r.id and answered_at is null) then 'submitted' else r.status end,
    'info_answered', 'organizer', null, null, p_text);
end $$;

create function public.still_interested(p_request uuid, p_chat bigint, p_organizer uuid default null) returns void
language plpgsql set search_path = '' as $$
declare r public.requests;
begin
  select q.* into r from public.requests q join public.organizers g on g.id = q.organizer_id where q.id = p_request and (g.tg_chat_id = p_chat or (p_chat is null and g.id = p_organizer)) for update of q;
  if not found then raise exception 'not_found'; end if;
  if r.status <> 'expired' then raise exception 'already_changed'; end if;
  insert into public.messages(organizer_id, request_id, sender, kind, body, needs_reply) values (r.organizer_id, r.id, 'organizer', 'still_interested', 'I’m still interested', true);
  perform public.move_request(r.id, 'in_discussion', 'still_interested', 'organizer');
end $$;

revoke execute on function public.my_open_offer(uuid, bigint, uuid) from public, anon, authenticated;
grant execute on function public.my_open_offer(uuid, bigint, uuid) to service_role;
revoke execute on function public.accept_offer(uuid, bigint, uuid) from public, anon, authenticated;
grant execute on function public.accept_offer(uuid, bigint, uuid) to service_role;
revoke execute on function public.decline_offer(uuid, bigint, uuid) from public, anon, authenticated;
grant execute on function public.decline_offer(uuid, bigint, uuid) to service_role;
revoke execute on function public.counter_offer(uuid, bigint, numeric, text, uuid) from public, anon, authenticated;
grant execute on function public.counter_offer(uuid, bigint, numeric, text, uuid) to service_role;
revoke execute on function public.answer_info(bigint, bigint, text, uuid) from public, anon, authenticated;
grant execute on function public.answer_info(bigint, bigint, text, uuid) to service_role;
revoke execute on function public.still_interested(uuid, bigint, uuid) from public, anon, authenticated;
grant execute on function public.still_interested(uuid, bigint, uuid) to service_role;

commit;
