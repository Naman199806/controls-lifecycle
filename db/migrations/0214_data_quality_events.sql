-- 0214 Data you can trust (brief 214). Additive: one more notification event type, "data_quality", so a signal frozen
-- during production can raise ONE in-app notification to the Controls team (dedupe_key makes it once per episode).
-- The checks themselves keep no table: they are fixed rules over connection_signal, read when the page opens and
-- by the worker job. Read-only toward plant systems.
do $$
declare c text;
begin
  select conname into c from pg_constraint
   where conrelid = 'notification_event'::regclass and contype = 'c' and pg_get_constraintdef(oid) like '%event_type%';
  if c is not null then
    execute format('alter table notification_event drop constraint %I', c);
  end if;
end $$;
alter table notification_event add constraint notification_event_event_type_check
  check (event_type in ('ticket_assigned', 'ticket_escalated', 'ticket_comment', 'ticket_status', 'signoff_requested',
                        'line_book_changed', 'safety_alert', 'data_quality'));
