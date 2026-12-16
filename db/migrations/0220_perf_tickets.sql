-- 0220 Speed with a year of data (brief 220). Same rows visible to the same people as 0074; only faster.
--
-- ticket_visible() is a SECURITY DEFINER function, so Postgres cannot inline it: it ran once for every ticket a query
-- looked at, and once more for every comment, assignee and file row. With 17,000 tickets in a plant one list page took
-- about a second. Now:
--   * ticket: an unrestricted ticket needs no call (the tenant_isolation policy already limits it to my tenants);
--   * child tables: the tickets hidden from me are worked out once per query (only restricted ones can be hidden)
--     and each row is checked against that set.

create index ticket_restricted_idx on ticket (tenant_id) where restricted;

create or replace function my_hidden_ticket_ids() returns setof uuid
language sql stable security definer set search_path = public as $$
  select t.id from ticket t
   where t.restricted
     and t.tenant_id in (select my_tenant_ids())
     and t.owner_id is distinct from auth.uid()
     and t.tenant_id not in (select my_admin_tenant_ids())
     and not exists (select 1 from ticket_assignee a where a.ticket_id = t.id and a.user_id = auth.uid())
$$;

alter policy restricted_visibility on ticket using (not restricted or ticket_visible(id));
alter policy restricted_visibility on ticket_assignee using (ticket_id not in (select my_hidden_ticket_ids()));
alter policy restricted_visibility on ticket_event using (ticket_id not in (select my_hidden_ticket_ids()));
alter policy restricted_visibility on ticket_attachment using (ticket_id not in (select my_hidden_ticket_ids()));
alter policy restricted_visibility on ticket_link using (ticket_id not in (select my_hidden_ticket_ids()));
alter policy restricted_visibility on ticket_follower using (ticket_id not in (select my_hidden_ticket_ids()));

-- A ticket's comments and files are looked up by ticket_id; the 0074 indexes start with tenant_id, which row-level
-- security does not turn into an index condition, so each row of a list page scanned the whole table.
create index ticket_event_by_ticket_idx on ticket_event (ticket_id, at, id);
create index ticket_attachment_by_ticket_idx on ticket_attachment (ticket_id, created_at);
