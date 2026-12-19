# 280 Read the PLC directly

Why: many plants have no OPC UA server or MQTT broker in front of their PLCs. The collector must read the controllers themselves, live, without Kepware or Ignition.

Own: new `services/collector/src/collector/sources/plc/**` and its tests; config keys in `config.py`, documented in `docs/collector.md`.

1. **Drivers, read-only:**
   - Rockwell Logix over EtherNet/IP CIP (tag reads, multi-tag packets, UDT members);
   - Siemens S7-300/400/1200/1500 over S7comm (DB and bit addresses, PUT/GET note for 1200/1500);
   - Modbus TCP (coils, discrete, holding, input registers, with scaling);
   - Mitsubishi MC protocol (3E frame, D/M/X/Y).
   Each is a `Source` like `opcua.py`, emitting the same samples to the outbox.
2. **Gentle on the controller:** a poll budget per PLC (max requests per second and max tags per packet), exception-based reads where the protocol allows, back-off on errors, and a connection-count cap. The defaults are safe for a running line.
3. **Simulators in CI:** libplctag's ab_server for Logix, snap7's server for S7, pymodbus for Modbus, and a small MC responder. Cover disconnects, PLC restarts and bad tag names.
4. **Doctor:** `collector doctor` checks reach, reads one tag per PLC, and reports the round-trip time and the load the configured poll adds.

Hard rule from CLAUDE.md: read-only toward plant systems, always. No code path may write a tag, download a program, change a mode or acknowledge an alarm; a test proves each driver has no write call. Synthetic data and simulators only. Done means: your own unit tests, tsc and lint where web is touched, and simulator tests in CI. Normal PR, report under 200 words.
