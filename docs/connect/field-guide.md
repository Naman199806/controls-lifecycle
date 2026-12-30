# Field guide for plant IT: connect a line in one visit

For the IT or controls person who opens the firewall and makes the account. Read-only toward your plant, always: nothing
here writes to a PLC, broker, historian or MES. Each claim below names the automated test that proves it
(see [How each claim is tested](#how-each-claim-is-tested)); the tests run against real OPC UA and MQTT server software, not mocks.

## 1. What leaves your network, and what comes in

| Path | Port | Direction | Who opens it |
|---|---|---|---|
| Collector PC to OPC UA server | TCP 4840 (the server's own port) | inside your plant | you, collector host to server only |
| Collector PC to MQTT broker | TCP 8883 with TLS, or 1883 inside a closed network | inside your plant | you, collector host to broker only |
| Collector PC to our API | TCP 443 (HTTPS) | outbound only | you, allow the one address we give you |

* **Outbound-only option.** The collector starts every connection to us. We never connect in: no inbound rule, no listening port, no
  VPN, no remote desktop. If your policy forbids even 443 from the plant network, put the collector in the DMZ: the plant side then
  only needs the two inside-the-plant rows above, and the DMZ host carries the single outbound 443 rule.
* If 443 is down, the collector keeps what it read on its own disk and sends it when the link returns. Nothing is invented for the gap (claim 7).

## 2. Read-only account checklist

Tick each before the first connection.

- [ ] A dedicated account (`controls-ro`), not a person's login and not an administrator.
- [ ] OPC UA: role with **Read and Browse only**. No Write, no Call (methods), no history write. Per-vendor steps: [opcua.md](opcua.md).
- [ ] MQTT: a user allowed to **subscribe only**, on the topics below. No publish permission, so it cannot post a command. Sparkplug: `spBv1.0/<group>/NBIRTH`, `DBIRTH`, `NDATA`, `DDATA`. Never `NCMD` or `DCMD`.
- [ ] Password in a variable on the collector PC (`password_env`), never in the file we generate and never typed into the web app.
- [ ] Security mode **SignAndEncrypt** if your server offers it; the collector also supports Sign and None (use None only on an isolated test network).
- [ ] The account **cannot** change any mapped tag. The collector checks this at start and refuses to run if it could; our setup kit makes the same check and the list must be empty. Fix the account on the server, not in our software (claim 5).

## 3. Connect, step by step

1. Install the collector on a PC or VM that can reach the server and the internet ([collector.md](collector.md)).
2. In the app: Settings, Integrations, Live connections, **Connect a line**. Save the generated `line.toml` next to the collector and set the password variable.
3. Run `python -m collector.mapping test --config line.toml`. It browses, reads one value of each tag and reports. The page shows the result.
4. **Map signals.** Search the browsed tags, or map a whole line at once with a name pattern: `**/State` as Run state, `**/GoodCount` as Good count. `*` stays in one folder, `**` crosses folders. A machine gets each role once; a clash is named, never merged (claim 8).
5. **Preview.** Five minutes of the mapped values and the stops and counts they make. Nothing is saved until you turn the connection on.
6. **Turn on.** Then watch **Health**: each tag's last value and age, and, when one is stale, the reason in plain words.

## 4. When something is wrong

| What the page says | Cause | What to do |
|---|---|---|
| The collector has not reported | Collector service stopped, or no route to our address | Restart the service; check port 443 (claim 7) |
| The collector cannot reach the plant server | Server down or power-cycled, or the rule changed | Nothing else: the collector reconnects when the server is back (claim 3; the collector's own restart handling is also run by the plant-in-a-box rig, see [test-before-plant.md](test-before-plant.md)) |
| The server's certificate is not the one that was trusted | The server certificate was renewed or replaced | If you did it on purpose, tell us and we re-trust the new certificate fingerprint with you. If not, stop and ask who did (claim 4) |
| The server refused the security mode, user or certificate | Wrong password, account disabled, or the collector certificate is not trusted on the server | Trust the collector's certificate on the server and check the account (claim 2) |
| The server's clock is N minutes behind | PLC or server clock drifted | Fix the PLC clock (NTP). Stored times shift by exactly that much until then (claim 6) |
| The tag does not exist / read-only account cannot read it | A tag was renamed or permissions changed | Browse again and pick the new name, or grant read access (claim 9) |

Still stuck: on the connection page, **Download diagnostic file**, open it in a text editor to see what it holds, and send it to us. It has
each tag's last value, age and reason, recent events and versions. Passwords, keys, tokens and certificate contents are removed (claim 10).

## 5. Roll back

Because the collector only reads, there is nothing to undo on the PLC, broker or historian.

1. In the app, **Turn off** the connection (data stops, history stays). Or skip this and do step 2.
2. On the collector PC: stop and uninstall the service (`sc stop` / `sc delete` for the Windows service, or `docker rm -f` for the container).
3. On the server: disable or delete the `controls-ro` account, and remove the collector's certificate from the trusted list.
4. Close the firewall rows from section 1.
5. To delete what we stored, ask us and we confirm in writing.

## 6. Before the visit

Days before, send the shop the page **Before the visit** (`/before-visit`, no account needed; the connect page has a
button that copies the link). Seven questions, none needs a programmer. The answer is *We can read this*, *We can, if ...*,
*We cannot today*, or *Ask us* for a model we do not know. It comes from fixed rules in one file
(`apps/web/features/before-visit/rules.ts`), each naming the document it rests on; no AI decides. Nothing typed there
is sent or stored: the shop copies or prints the answer and sends it. `/before-visit/list` is the one-page visit list.

What no answer promises:

* A **parts count** needs a counter in the PLC. No counter on the screen usually means none to read.
* The **reason for a stop** needs a fault code in the PLC; otherwise a person says.
* **History**: nothing from before we connect, except where a historian or OPC UA server keeps it.
* **Tag names**: read directly, a PLC gives no list. The controls engineer (or the program export) names them.
* It also needs a free network port, a Windows PC on the same network that may stay on, and somebody who may say yes.

### Which controllers we can read

| Maker, model as printed | Directly | What it needs |
|---|---|---|
| Rockwell 1756-L8x, 5069-L, 1769-L..E (ControlLogix, CompactLogix) | yes, EtherNet/IP | tag names, External Access not None |
| Rockwell 1756-L6x, L7x | yes, EtherNet/IP | the same, and an Ethernet module in the rack |
| Siemens S7-1200, S7-1500 | yes, S7 protocol | PUT/GET permitted, a non-optimised data block |
| Siemens S7-300, S7-400 | yes, S7 protocol | a PN port or an Ethernet CP, addresses |
| Mitsubishi iQ-R, iQ-F (FX5), Q with built-in Ethernet (UDE, UDV) | yes, MC protocol 3E | a 3E port opened in GX Works, device numbers |
| Rockwell Micro800, MicroLogix, SLC; Siemens LOGO!, S7-200; Mitsubishi FX3 and earlier | no driver | an OPC UA server in front of it |
| Anything else | ask us | never promised from the questions |

An OPC UA server or MQTT broker that already shows the machine's values is read instead ([opcua.md](opcua.md),
[mqtt.md](mqtt.md)). A model we do not know stays *ask us* even then. The direct drivers are described in
[collector.md](../collector.md); they are tested against simulators, not against every controller in this table.

### The check on a laptop: `collector reach`

At the machine, or by the shop's own person, with nothing installed and no internet:

```
collector.exe reach 192.168.0.10
collector.exe reach opc.tcp://192.168.0.10:4840 --user controls-ro
collector.exe reach 192.168.0.20 --kind siemens --tag DB1.DBX0.0 --tag DB1.DBD2
```

It says whether the device answers, on which port, which security setting fits, and which tags look like a running
state and a counter, then `RESULT:` with the same three answers, and writes `reach-<date>.txt` to send us. Without a
port it tries only the usual ones (4840, 8883, 1883, 44818, 102, 502, 5007) on that one address, one at a time; it never
scans a network and it stops after a minute. It only reads. The password is asked for, never written; the file holds the
address, the answers and at most five tag values. Exit code: 0 we can read it, 1 we can if, 2 we cannot today.
Options: `--kind`, `--user`, `--security`, `--certificate`, `--private-key`, `--ca-file`, `--topic`, `--slot`, `--out`.

## How each claim is tested

All run in CI by `.github/workflows/plantkit-real-servers.yml`. Locally: `pip install -e "packages/integrations/plantkit[dev]" amqtt`, then `pytest packages/integrations/plantkit`.

| # | Claim | Test |
|---|---|---|
| 1 | Security modes None, Sign, SignAndEncrypt all connect and read | `test_none_browse_and_read`, `test_secured_modes_connect` |
| 2 | Wrong password or untrusted certificate is refused, and the password is never echoed | `test_username_login_right_and_wrong_password`, `test_certificate_login_trusted_and_untrusted` |
| 3 | After a server restart the kit reconnects on the same port, and fails with a clear error while it is away | `test_server_restart_then_reconnect_on_same_port` |
| 4 | A renewed server certificate is reported and never silently trusted or retried | `test_server_certificate_rotation_is_reported_not_trusted` |
| 5 | A login that could write a tag is detected, and the kit has no write or method call | `test_writable_tag_is_flagged_and_nothing_can_write`, `test_no_write_or_method_call_anywhere_in_the_package` |
| 6 | A PLC clock 3 minutes behind is measured | `test_plc_clock_three_minutes_behind_is_measured` |
| 7 | Bad quality is never a value; an unreachable server is a clear error; MQTT never publishes | `test_bad_quality_is_reported_not_stored_as_a_value`, `test_unreachable_endpoint_is_a_clear_error`, `test_discovers_sparkplug_and_plain_topics_and_never_publishes` |
| 8 | Name patterns map a whole line, and a clash is named | `test_bulk_map_by_name_pattern_maps_every_machine`, `test_a_second_tag_for_the_same_machine_and_role_is_flagged_not_silently_merged` |
| 9 | Each stale reason is one plain sentence with a fix | `test_stale_reason_in_plain_words` |
| 10 | The diagnostic bundle has no secret | `test_bundle_has_no_secrets_anywhere` |
| 11 | MQTT command topics and a bare `#` are refused | `test_command_topics_and_bare_hash_are_refused_before_connecting` |

Not covered here, said plainly: the real-server tests use a real OPC UA stack (asyncua) and the Mosquitto and EMQX brokers, but not yet
Eclipse Milo or open62541, and not your PLC's own quirks. The soak test in [test-before-plant.md](test-before-plant.md) runs the same checks
on your demo equipment. Sparkplug metrics inside a payload are decoded by the collector, not by the setup kit, which lists the topics.
