-- Brief 345: a live connection (brief 113) writes each machine's state to live_source, so the map, the floor screen
-- and the machine card see it. Its kinds are wider than the two the first collectors had (0024). Additive.
alter table live_source drop constraint if exists live_source_kind_check;
alter table live_source add constraint live_source_kind_check
  check (kind = any (array['opcua', 'mqtt', 'sql', 'pi', 'canary', 'mes_rest', 'mes_sql', 'plc']));
