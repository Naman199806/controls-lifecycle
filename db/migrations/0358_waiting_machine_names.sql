-- 0358 A machine name nobody knows waits for a person (brief 358). Additive only.
--
--  * known_name: a person can now answer "none of our machines" (a machine answer with no line, no machine, same =
--    false), so the rows stop waiting and the name is not asked again.
--  * mes_import.waiting_rows: rows of an import whose machine name is still a question.

alter table known_name alter column line_id drop not null;
alter table known_name drop constraint known_name_kind_target;
alter table known_name add constraint known_name_kind_target check (
  (kind = 'line' and line_id is not null and machine_id is null)
  or (kind = 'machine' and (machine_id is null) = (line_id is null) and (machine_id is not null or not same)));

alter table mes_import add column waiting_rows integer not null default 0 check (waiting_rows >= 0);
