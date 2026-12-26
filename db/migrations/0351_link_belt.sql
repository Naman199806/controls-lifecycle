-- 0351 Belts that stay attached (brief 351): a link may say which conveyor draws it, how wide it is and the corners a
-- person dragged: {"item_id", "width_mm", "corners"}. Null is a link without a belt, as every link before this. Kept on
-- the link, inside its version, so publishing and restoring carry it. Additive only.
alter table layout_link add column belt jsonb check (belt is null or jsonb_typeof(belt) = 'object');
