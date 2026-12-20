-- The Upwork lane (SCOPE.md section 4, M17). Released with M13 to M17.
--
-- An Upwork lead starts as "bid only". The collector then looks for an open route: the
-- public contact route on the own site of a business the post names, or the same request
-- posted openly elsewhere. The result is saved here with one line in the outcome log.
-- The owner sends every message by hand. The database enforces the lane's limits on the
-- owner's "Replied" button: 5 outside contacts a day (Asia/Karachi day) and one message per
-- business. Nothing here is about a person, and nothing here is written to the run logs.

alter table public.leads add column lane_result text
  check (lane_result in ('named_business', 'same_request', 'bid_only', 'business_contacted'));
alter table public.leads add column lane_at timestamptz;
alter table public.leads add column contact_key text;   -- the business's site (host): one message per business
create index leads_contact_key_idx on public.leads (contact_key) where contact_key is not null;
create index leads_lane_idx on public.leads (first_seen_at desc) where lane_at is null and status = 'new';

-- The outcome log gains "routed": the lane's result for one lead (its route: outside_contact or bid_only).
alter table public.lead_events drop constraint lead_events_event_check;
alter table public.lead_events add constraint lead_events_event_check check (event in
  ('found', 'alerted', 'replied', 'answered', 'skipped', 'won', 'lost', 'reopened', 'routed'));

-- Save the lane's result for a lead, once, and log it. False when the lead is gone or was
-- already routed. Only outside_contact and bid_only are lane routes.
create function public.save_lane_result(
  p_lead_id uuid, p_result text, p_route text, p_route_detail text,
  p_business_url text, p_contact_key text, p_brief jsonb)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare
  v_lead public.leads%rowtype;
begin
  if p_result not in ('named_business', 'same_request', 'bid_only', 'business_contacted')
     or p_route not in ('outside_contact', 'bid_only')
     or (p_route = 'outside_contact') <> (p_result in ('named_business', 'same_request')) then
    return false;
  end if;
  select * into v_lead from public.leads where id = p_lead_id for update;
  if not found or v_lead.lane_at is not null then
    return false;
  end if;
  update public.leads
     set lane_result = p_result,
         lane_at = now(),
         route = p_route,
         route_detail = case when p_route = 'outside_contact' then p_route_detail else route_detail end,
         business_url = coalesce(p_business_url, business_url),
         contact_key = p_contact_key,
         brief = coalesce(p_brief, brief),
         brief_at = case when p_brief is not null then now() else brief_at end
   where id = p_lead_id;
  insert into public.lead_events (lead_id, source, event, score, route)
  values (p_lead_id, v_lead.source, 'routed', v_lead.score, p_route);
  return true;
end;
$$;
revoke all on function public.save_lane_result(uuid, text, text, text, text, text, jsonb) from public, anon, authenticated;
grant execute on function public.save_lane_result(uuid, text, text, text, text, text, jsonb) to service_role;

-- The owner's buttons (migration 7), now with the Upwork lane's limits on "replied" for an
-- outside contact: at most 5 a day (Asia/Karachi day, counted from the outcome log) and never
-- a second message to a business already contacted. Same behaviour otherwise.
create or replace function public.lead_action(p_lead_id uuid, p_action text)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
  v_lead public.leads%rowtype;
  v_status text;
  v_event text;
  v_today int;
begin
  if p_action not in ('replied', 'skipped', 'won', 'lost', 'answered', 'reopen') then
    return jsonb_build_object('ok', false, 'reason', 'unknown_action');
  end if;
  select * into v_lead from public.leads where id = p_lead_id for update;
  if not found then
    return jsonb_build_object('ok', false, 'reason', 'not_found');
  end if;
  if p_action = 'replied' and v_lead.route = 'outside_contact' and v_lead.status not in ('replied', 'won', 'lost') then
    perform pg_advisory_xact_lock(hashtext('lead_outside_contact'));   -- two clicks at once count as two
    select count(*) into v_today
      from public.lead_events e
     where e.event = 'replied' and e.route = 'outside_contact'
       and e.at >= (date_trunc('day', now() at time zone 'Asia/Karachi') at time zone 'Asia/Karachi');
    if v_today >= 5 then
      return jsonb_build_object('ok', false, 'reason', 'outside_contact_daily_limit');
    end if;
    if v_lead.contact_key is not null and exists (
         select 1 from public.leads l
          where l.contact_key = v_lead.contact_key and l.id <> v_lead.id
            and (l.status in ('replied', 'won', 'lost') or l.answered_at is not null)) then
      return jsonb_build_object('ok', false, 'reason', 'business_already_contacted');
    end if;
  end if;
  if p_action = 'answered' then
    v_status := case when v_lead.status = 'new' then 'replied' else v_lead.status end;
    v_event := 'answered';
    update public.leads
       set answered_at = coalesce(answered_at, now()),
           status = v_status,
           status_at = case when v_status <> v_lead.status then now() else status_at end
     where id = p_lead_id;
  elsif p_action = 'reopen' then
    v_status := 'new';
    v_event := 'reopened';
    update public.leads set status = 'new', status_at = now() where id = p_lead_id;
  else
    v_status := p_action;
    v_event := p_action;
    if v_lead.status = p_action then
      return jsonb_build_object('ok', true, 'status', v_status, 'changed', false);
    end if;
    update public.leads set status = p_action, status_at = now() where id = p_lead_id;
  end if;
  insert into public.lead_events (lead_id, source, event, score, route)
  values (p_lead_id, v_lead.source, v_event, v_lead.score, v_lead.route);
  return jsonb_build_object('ok', true, 'status', v_status, 'changed', true);
end;
$$;
revoke all on function public.lead_action(uuid, text) from public, anon, authenticated;
grant execute on function public.lead_action(uuid, text) to service_role;

-- How many outside contacts the owner has marked today (Asia/Karachi day): the Projects page
-- shows "n of 5".
create function public.outside_contacts_today()
returns int language sql stable security invoker set search_path = '' as $$
  select count(*)::int
    from public.lead_events e
   where e.event = 'replied' and e.route = 'outside_contact'
     and e.at >= (date_trunc('day', now() at time zone 'Asia/Karachi') at time zone 'Asia/Karachi');
$$;
revoke all on function public.outside_contacts_today() from public, anon, authenticated;
grant execute on function public.outside_contacts_today() to service_role;
