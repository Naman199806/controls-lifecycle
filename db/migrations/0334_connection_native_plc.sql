-- Brief 334: a live connection may be a native PLC driver (Rockwell, Siemens, Modbus, Mitsubishi), read-only, run by
-- the installed collector. Additive: the list of kinds only grows.
alter table connection drop constraint if exists connection_kind_check;
alter table connection add constraint connection_kind_check
  check (kind in ('opcua', 'mqtt', 'sql', 'pi', 'canary', 'mes_rest', 'mes_sql', 'plc'));
