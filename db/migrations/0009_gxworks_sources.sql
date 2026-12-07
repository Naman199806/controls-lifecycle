-- Found while seeding staging: devices parsed from Mitsubishi GX Works CSVs (and nameplate photos)
-- could not be saved, because 0001's CHECK constraints predate those sources.
alter table device drop constraint if exists device_source_check;
alter table device add constraint device_source_check
  check (source in ('l5x', 'aml', 'gxworks_csv', 'photo', 'nameplate_photo', 'scan', 'manual'));

alter table document drop constraint if exists document_kind_check;
alter table document add constraint document_kind_check
  check (kind in ('l5x', 'aml', 'gxworks_csv', 'storeroom', 'cmms', 'mes', 'photo', 'manual', 'other'));
