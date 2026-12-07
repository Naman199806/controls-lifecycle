-- 0008: composite indexes for keyset pagination on the two hot child lists (brief 45, load test).
-- Additive only. See docs/runbooks/capacity.md for the EXPLAIN ANALYZE before/after.
--
-- store._sql.paged_by_id pages with `where <parent> = :p [and id > :after] order by id limit n`.
-- With only (storeroom_id) / (machine_id, name) available, Postgres either walks the primary key
-- across every tenant's rows and filters (storeroom_item) or reads the whole parent and sorts
-- (device). Coverage drains every storeroom page per call, so its cost grew with the total number
-- of items in the database, not with the storeroom size.
--
-- On a live database build these with CREATE INDEX CONCURRENTLY outside a transaction.

create index if not exists storeroom_item_storeroom_id_id_idx on storeroom_item (storeroom_id, id);
create index if not exists device_machine_id_id_idx on device (machine_id, id);
