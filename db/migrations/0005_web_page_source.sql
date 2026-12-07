-- 0005: lifecycle review queue (brief 35).
-- Additive only: widen extraction.source_kind with 'web_page' (lifecycle research on vendor pages)
-- and keep the reviewer's reason when a proposal is rejected.

alter table extraction drop constraint if exists extraction_source_kind_check;
alter table extraction add constraint extraction_source_kind_check
  check (source_kind in ('l5x', 'aml', 'gxworks_csv', 'nameplate_photo', 'manual_pdf',
                         'storeroom_csv', 'chat', 'web_page'));

alter table extraction add column if not exists review_reason text
  check (review_reason is null or char_length(review_reason) <= 1000);
