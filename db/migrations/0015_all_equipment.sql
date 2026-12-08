-- 0015 All-equipment taxonomy (data/taxonomy/equipment.yml v1). Additive: widens category checks so
-- Racklore covers every asset in a plant (compressors, tools, instruments, ...), not only controls.
alter table machine drop constraint if exists machine_category_check;
alter table machine add constraint machine_category_check check (category in (
  'plc_cell', 'robot_cell', 'vision_system', 'motion_drive',
  'compressor', 'pump', 'hydraulic_unit', 'pneumatics', 'hvac_chiller', 'boiler', 'electrical_distribution',
  'cnc_machine', 'servo_press', 'injection_molding', 'ultrasonic_welder', 'welding', 'powder_coating',
  'packaging', 'conveyor', 'material_handling',
  'power_tools', 'test_measurement', 'lab_instrument', 'other'));

alter table machine_profile drop constraint if exists machine_profile_category_check;
alter table machine_profile add constraint machine_profile_category_check check (category in (
  'plc_cell', 'robot_cell', 'vision_system', 'motion_drive',
  'compressor', 'pump', 'hydraulic_unit', 'pneumatics', 'hvac_chiller', 'boiler', 'electrical_distribution',
  'cnc_machine', 'servo_press', 'injection_molding', 'ultrasonic_welder', 'welding', 'powder_coating',
  'packaging', 'conveyor', 'material_handling',
  'power_tools', 'test_measurement', 'lab_instrument', 'other'));

alter table catalog_part drop constraint if exists catalog_part_category_check;
alter table catalog_part add constraint catalog_part_category_check check (category in (
  'cpu', 'io', 'comms', 'drive', 'motor', 'hmi', 'power', 'safety', 'sensor', 'pneumatic', 'hydraulic',
  'mechanical', 'consumable', 'tool', 'instrument', 'equipment', 'other'));
