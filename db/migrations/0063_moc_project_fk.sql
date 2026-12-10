-- 0063 (brief 137): moc_link.project_id gets its foreign key to project(id).
--
-- 0055 (brief 125, management of change) created moc_link.project_id without a foreign key because the project table
-- (0054, brief 124) was owned by another brief at the time. Both are merged now, so the link is enforced:
--  * a link names a project that exists (no dangling ids);
--  * deleting a project deletes the MOC evidence links that point at it, like the other link targets
--    (plc_change, process_parameter, library_revision all cascade). The MOC request itself stays.
-- Expand-only: links whose project no longer exists are removed first (they could never be shown), then the
-- constraint is added NOT VALID and validated, so the table is not locked for the whole check.

delete from moc_link k
 where k.project_id is not null
   and not exists (select 1 from project p where p.id = k.project_id);

alter table moc_link
  add constraint moc_link_project_fk foreign key (project_id) references project(id) on delete cascade not valid;

alter table moc_link validate constraint moc_link_project_fk;

create index if not exists moc_link_project_idx on moc_link (project_id);
