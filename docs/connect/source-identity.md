# Who the source says it is

When the collector connects, it asks the source who it is, **with reads only**, and sends the answer with its
heartbeat. It is what the device claims, not a proof: anything on the network can claim any name, and the pages say so.

## What is read

| Source | Request | What it can give |
|---|---|---|
| OPC UA | Read of `Server/ServerStatus/BuildInfo` and `NamespaceArray`; the certificate of the session | manufacturer, product, product address, version, namespaces, SHA-256 of the server's certificate |
| Rockwell | CIP `Get_Attributes_All` (0x01) on the Identity object | vendor, product name, revision, serial number |
| Siemens | S7 "read SZL" 0x001C and 0x0011 | maker's entry, module name and order number, firmware, serial number |
| Modbus TCP | Read Device Identification (0x2B / 0x0E) | vendor, product name, revision |
| Mitsubishi | MC command 0101, read type name | the CPU model name, nothing else |
| MQTT | subscribe to `$SYS/broker/version`; Sparkplug topics already heard | the broker's version where it publishes one, Sparkplug nodes |

SQL, PI and MES sources are not asked.

## Rules and limits

- **Offering nothing is a normal answer.** Many devices do not support the request.
- **It never stops the values.** A refused, late (15 s) or unreadable answer is dropped. A PLC driver then opens a
  fresh session, on the same single connection, and does not ask again at once. A broker that drops the collector right
  after the version subscription is not asked again until the collector restarts.
- **Plain text.** Control characters are removed, each value is cut at 120 characters and lists at 20 entries
  (`packages/rules/src/rules/source_identity.py`). Nothing is rendered as HTML.
- **A change is told once**, to the people who get that connection's alerts, with before, after and the time. Values
  keep coming and nothing is blocked. With the same serial number and a new version it reads "software updated"; a new
  serial number reads "another device"; a source that offers neither a serial number nor a certificate reads "changed",
  without saying which. A field that is simply missing is not a change. A change straight back within 10 minutes is not
  told again (two collector PCs that disagree).
- **Simulator** is read only from the names in `packages/rules/src/rules/known_simulators.py`, each with its source.
  No vendor PLC emulator is listed yet: their own words for themselves could not be checked.
- **The serial number is plant data.** It is stored in the company's own row, is in its data export, is deleted with
  the connection, and is not written to logs or alert texts.

An older collector sends none; the connection page says so.
