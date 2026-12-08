-- Robot programs and alarm logs (brief 74). Additive only.
--  * device.source / document.kind accept the robot exports: FANUC .LS (and controller summary),
--    ABB RAPID (and system summary), exported robot alarm logs.
--  * document.machine_id + document.metadata: a robot program or alarm log is attached to the machine
--    it came from, with its parsed summary as JSON (programs, I/O map, called routines; or the alarm
--    events). Program files and alarm logs create no devices, so the device.source_document_id link
--    cannot find them. Existing rows keep null.
alter table device drop constraint if exists device_source_check;
alter table device add constraint device_source_check
  check (source in ('l5x', 'aml', 'gxworks_csv', 'photo', 'nameplate_photo', 'scan', 'manual', 'fanuc_ls', 'abb_rapid', 'robot_alarm_csv'));

alter table document drop constraint if exists document_kind_check;
alter table document add constraint document_kind_check
  check (kind in ('l5x', 'aml', 'gxworks_csv', 'storeroom', 'cmms', 'mes', 'photo', 'manual', 'other', 'fanuc_ls', 'abb_rapid', 'robot_alarm_csv'));

alter table document add column machine_id uuid references machine(id) on delete set null;
alter table document add column metadata   jsonb
  check (metadata is null or (jsonb_typeof(metadata) = 'object' and octet_length(metadata::text) <= 8388608));

create index document_machine_kind_idx on document (machine_id, kind, created_at desc)
  where machine_id is not null;
