-- 0350 Locked layout items (brief 350): a locked item is not moved, sized, turned or removed in the editor until a
-- person unlocks it (walls and columns read from a floor plan start locked). Additive only.
alter table layout_item add column locked boolean not null default false;
