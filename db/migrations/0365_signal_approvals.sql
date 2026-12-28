-- 0365 Signals approved in groups (brief 365). Additive only.
--
--  * signal_map.approval_id: the rows one approval covered, so a person can undo them in one step. Null: saved by
--    hand in the signal table.
--  * connection.candidates_until: while a person is looking at the approval screen, the collector also reads the
--    tags waiting for approval, so their values show before anyone says yes. Read-only, as all of it is.
alter table signal_map add column approval_id uuid;
alter table connection add column candidates_until timestamptz;
