-- 0073 A third stop class (brief 163): planned, but OEE counts it as lost time. Additive only.
--
--  * downtime_event.oee_loss: does OEE count this stop as lost time? Evocon and many MES exports have
--    "Planned - Included in OEE" (cleaning, changeovers): planned = true and oee_loss = true.
--    "Planned - Not included in OEE": planned, not a loss. Unplanned: always a loss.
--    rules.kpi.oee availability counts every OEE loss; unplanned downtime, impact and what-to-fix-first keep
--    reading `planned`, so they do not move.
--  * Backfill: oee_loss = not planned, the meaning every existing row had.
--  * Writers that do not know the column yet (alarm history, live connections, table import) keep working: a
--    trigger fills oee_loss = not planned on insert when it is not given.
-- RLS: downtime_event already has tenant isolation (0019). Read-only toward the plant.

alter table downtime_event add column oee_loss boolean;
update downtime_event set oee_loss = not planned where oee_loss is null;

create or replace function downtime_event_default_oee_loss() returns trigger
language plpgsql as $$
begin
  if new.oee_loss is null then
    new.oee_loss := not new.planned;
  end if;
  return new;
end;
$$;

create trigger downtime_event_default_oee_loss
  before insert on downtime_event
  for each row execute function downtime_event_default_oee_loss();

alter table downtime_event alter column oee_loss set not null;
