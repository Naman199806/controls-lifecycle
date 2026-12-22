-- 0318 Which way a machine's 3D model faces (brief 318): quarter turns, clockwise seen from above, on top of the
-- machine's rotation in the floor plan. Additive only; a model uploaded before this stays as it was (0).

alter table machine_model add column turn_deg smallint not null default 0 check (turn_deg in (0, 90, 180, 270));
