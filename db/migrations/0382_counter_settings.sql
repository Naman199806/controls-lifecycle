-- 0382 A counter that rolls over (brief 382). Additive only: three columns on signal_map and one more event kind.
--
--  * signal_map.data_type: the integer type the source reports for this address, in its own words (OPC UA, direct PLC).
--  * signal_map.counter_limit: "starts again after N", set by a person. signal_map.counter_reset_by_hand: they say it
--    is reset by hand, so no drop is ever a wrap. Either wins over the rule (rules.signals.counter_step).
--  * connection_event.kind 'counter': who changed a counter's setting is on the connection's log.
-- Read-only toward the plant: these settings only change how our own numbers are counted.

alter table signal_map add column data_type text check (char_length(data_type) <= 40);
alter table signal_map add column counter_limit bigint check (counter_limit between 1 and 4294967295);
alter table signal_map add column counter_reset_by_hand boolean not null default false;
alter table signal_map add constraint signal_map_one_counter_setting
  check (counter_limit is null or not counter_reset_by_hand);

alter table connection_event drop constraint connection_event_kind_check;
alter table connection_event add constraint connection_event_kind_check
  check (kind in ('created', 'tested', 'test_failed', 'browsed', 'mapped', 'on', 'off', 'down', 'up', 'degraded',
                  'automation', 'counter'));
