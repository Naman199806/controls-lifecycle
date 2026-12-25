-- Brief 348: scanned pages that look like a table but gave no rows, so the manual can say which and why.
-- One entry per page: {"page": 3, "reason": "coarse" | "tilted" | "handwriting" | "unclear"}. Additive.

alter table machine_manual
  add column unread_tables jsonb not null default '[]'::jsonb check (jsonb_typeof(unread_tables) = 'array');
