-- 0331 Collector updates, for real (brief 331). Additive only.
--
--  * collector_release: the API now keeps the program file in object storage, in parts. file_parts counts the parts
--    received; file_ready_at is set only when they hash to the signed manifest's sha256. paused stops the offer until
--    resumed (halted still ends it for good).
--  * fleet_collector.updates_paused: a plant's admin holds one collector on its version.
-- Read-only toward plant systems: nothing here is written to a PLC, MES or CMMS.

alter table collector_release add column paused boolean not null default false;
alter table collector_release add column file_parts integer not null default 0 check (file_parts >= 0);
alter table collector_release add column file_ready_at timestamptz;

alter table fleet_collector add column updates_paused boolean not null default false;
