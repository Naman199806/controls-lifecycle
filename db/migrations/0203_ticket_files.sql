-- 0203 Ticket files on the server (brief 203).
-- Delete of a file = hide: the row and the bytes stay for audit, the file stops showing and stops downloading.
-- `upload_id` is the phone's own id for one upload: a retry after a dropped connection finds the row instead of adding a second.
-- Additive: older code ignores both columns. RLS is the table's existing tenant policy (0074).

alter table ticket_attachment add column hidden_at timestamptz;
alter table ticket_attachment add column hidden_by uuid references auth.users(id) on delete set null;
alter table ticket_attachment add column hidden_by_name text check (hidden_by_name is null or char_length(hidden_by_name) <= 120);
alter table ticket_attachment add column upload_id text check (upload_id is null or char_length(upload_id) between 8 and 80);

create unique index ticket_attachment_upload_idx on ticket_attachment (tenant_id, ticket_id, upload_id) where upload_id is not null;
