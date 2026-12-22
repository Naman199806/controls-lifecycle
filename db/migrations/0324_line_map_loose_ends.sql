-- 0324 Line map loose ends (brief 324). Additive only.
-- A draft counts its own saves, so a save made over a newer one can be told apart (two tabs, two people).
-- A machine's 3D model exported lying on its side is stood up with quarter turns about x and z, beside turn_deg (0318).

alter table line_layout add column revision integer not null default 1;

alter table machine_model
  add column tip_x_deg smallint not null default 0 check (tip_x_deg in (0, 90, 180, 270)),
  add column tip_z_deg smallint not null default 0 check (tip_z_deg in (0, 90, 180, 270));
