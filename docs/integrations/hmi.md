# Lineside HMI integration (brief 91)

The fault code lives on the lineside HMI and in the PLC. Racklore reads it the moment it appears and puts
the answer back on that same screen: what the code means, the first checks, the manual page, whether the
spare is on the shelf, whether it was seen before, and the open incident with a QR code to continue on a
phone. **Read-only, always:** nothing is ever written to the HMI or the PLC, and the HMI page has no
control that changes anything.

```
 HMI project export (alarm XML / CSV / XLSX) --upload--> alarm map (proposed) --a person confirms--> confirmed
                                                                                        |
 PLC / HMI OPC UA server --(read / subscribe)--> collector --GET /collector/alarm-map---+
     alarm word bit 0 -> 1                          | decodes bits (or A&C events)
                                                    v
                         POST /collector/events {state: faulted, reason_code: <fault code>}
                                                    |
                         downtime event + live state (KPIs, live status, incidents all see it)
                                                    |
 HMI browser --GET /hmi/{machine}?t=<view token>--> web page --GET /hmi/view/{machine} (X-HMI-Token)--> API
```

## 1. Import the alarm map

Machine → **Lineside HMI** (`/hmi/setup/{machine_id}`) → **Import alarm export**. Supported:

| HMI | Export | What is read |
|---|---|---|
| FactoryTalk View ME/SE | Alarm setup → Export to XML | `<triggers>` (bit / value) and `<messages>`: a bit trigger's message with trigger value N is **bit N-1** of the trigger word; the alarm number is the message identifier (else its trigger value) |
| FactoryTalk Alarms and Events | Tag-based alarm server export (XML) | `DigitalAlarm` (input tag + InputTrue / InputFalse), `AnalogAlarm` (level alarms are decoded by the server, via A&C events) |
| WinCC (TIA Portal) | HMI alarms → Export (CSV or XLSX) | ID, alarm text, trigger tag, trigger bit |
| Weintek EasyBuilder / Pro-face GP-Pro EX | Alarm (event) list CSV | row number = alarm number, read / bit address (`D-200.5` is word D-200 bit 5), content |

Each row becomes **proposed**. The review shows the counts and the fault codes the machine's confirmed
fault-code library does not know yet (add those from the manual on the Troubleshoot tab). By default an
alarm's fault code is its alarm number; change it where the manual uses another code (`104` → `E-104`).
Only **confirmed** rows are sent to collectors. XML is parsed with defusedxml (no DTDs, no entities).
Limits: 20 000 alarms per file, 10 MB.

## 2. Collector: decode alarms

Two sources, chosen per server:

* **OPC UA Alarms & Conditions** where the server offers them: each event's ConditionName (or message
  text) is looked up in the confirmed map.
* Otherwise the collector **reads the mapped alarm tags** (subscribe or poll) and decodes bit changes
  on the alarm word / INT / DINT (bit 31 of a negative DINT included), value-compare alarms and boolean
  alarms. The first reading after a (re)connect raises the alarms already active.

A newly raised alarm is sent as a `faulted` state event with `reason_code` = fault code and
`reason_text` = alarm text: the same upload shape as brief 85's state tags. Optionally (`clear_state =
"running"`) the machine goes back to running once its last alarm clears.

```toml
[[opcua.alarms]]                     # one entry per alarm word / tag node
node_id = "ns=2;s=DB_Alarms.AlarmWord1"
machine_id = "<machine uuid>"
tag = "DB_Alarms.AlarmWord1"         # as the alarm map names it
```

Or derive the nodes from the map with a template (`nodes_from_map(machine_id, alarms, "ns=2;s={tag}")`).
The collector refuses to start if its OPC UA user could write any alarm node (see opcua.md, "Create a
read-only user").

## 3. Live watch list

`GET /collector/watchlist?machine_id=` (API key, `ingest:write`) lists extra tags the platform wants
watched (a fault trace, the HMI view or a person, brief 92). The collector subscribes them read-only, with
node ids from the same template, and their values arrive through `POST /collector/samples`.
Engineers can see and add tags at `GET/POST /machines/{id}/live-watch`.

## 4. Alarm history (no live connection)

**Import alarm log**: a FactoryTalk View or WinCC alarm log CSV. In / Came in → active, Out / Went out →
cleared (Ack is ignored); or one row with an alarm time and a return time. Closed intervals become
downtime events (reason = mapped fault code) and feed KPIs and "seen before"; alarms still active at the
end of the file are counted, not stored. HMI clocks write local time: give the time zone.

## 5. The HMI view and tokens

`/hmi/{machine_id}?t=<token>`: full screen, high contrast, large type, refreshes every 5 s, built for
800×480 and 1280×800 panels, no login form. It shows "Not updated since …" if refreshes stop, so an
operator never trusts stale answers.

* **Tokens** are view-only, per machine, revocable; only their SHA-256 is stored. **HMI view** →
  **Create link** shows the link once. A token opens its own machine only (another machine: 403; revoked:
  401). The API rate-limits each token (60 requests per minute; the page needs 12).
* **QR sticker** (PDF, 100 × 70 mm) for HMIs that cannot embed a web page: scanning it opens the same view
  on a phone. Each sticker has its own token ("QR sticker") you can revoke.
* **Auto-open incident** (per machine, default on): a new live fault with no open incident opens one
  (brief 88's incidents; until those are installed the setting is stored and has no effect).
* `HMI_WEB_BASE_URL` (API setting): the web app address as seen from the plant, used in QR links. Without
  it the browser's Origin is used.

## 6. Network: the HMI never reaches the internet

Pick one of two supported paths. Both are outbound-only from the plant.

**A. HMI → on-site collector host (recommended).** The HMI browses to the collector PC on the plant network,
for example `http://racklore-collector.plant.local/hmi/<machine>?t=...`. A reverse proxy on that host
(IIS with ARR, or nginx) forwards to the cloud over HTTPS: `/racklore-api/*` to the API (prefix stripped)
and everything else (`/hmi/*`, `/_next/*`, fonts) to the web app. Build the web app with
`NEXT_PUBLIC_HMI_API_URL=/racklore-api` so the HMI page calls the API through the same host (the cloud web
app needs the same `/racklore-api` rewrite to the API). Only the collector host has outbound HTTPS (443) to
Racklore; the HMI talks to the collector only.

```nginx
location /racklore-api/ { proxy_pass https://api.racklore.example/; proxy_set_header Host api.racklore.example; }
location /              { proxy_pass https://app.racklore.example;  proxy_set_header Host app.racklore.example; }
```

**B. HMI → plant DMZ.** Publish the same reverse proxy in the plant DMZ (Purdue level 3.5). The HMI's
VLAN may reach the DMZ proxy on 443 only; the DMZ proxy reaches Racklore on 443.

Never give the HMI or the PLC network a route to the internet.

### One-page note for plant IT / OT

* **What it is:** a web page shown on a lineside HMI. It displays fault help. It cannot change anything:
  it has no buttons that act, and its token only allows reading one machine's fault view.
* **Data flow:** collector → Racklore: outbound HTTPS 443, API key, read-only OPC UA client on the plant
  side. HMI → collector or DMZ proxy: HTTP(S) on the plant network. No inbound connection from the internet,
  no port opened on the HMI or PLC.
* **Firewall rules:** collector host (or DMZ proxy) → Racklore API and web app, TCP 443. HMI → collector host
  or DMZ proxy, TCP 80/443. Collector → OPC UA server, TCP 4840 (or the server's port).
* **Credentials:** the OPC UA user is read-only (the collector refuses a user that can write); the HMI token
  is view-only, per machine, revocable at any time from the machine's HMI settings; tokens are stored hashed.
* **What leaves the plant:** alarm and state changes, mapped tag values. No HMI screens, recipes or
  programs.
* **Revoke everything:** revoke the HMI links in Racklore and remove the collector's API key.

## Troubleshooting

| Symptom | Look here |
|---|---|
| HMI page says "no view token" | the link lost its `?t=` part: create a new link |
| HMI page: 401 | token revoked or mistyped: create a new link |
| HMI page: 403 | the token is for another machine |
| Fault shows but no meaning | the fault code is not in the confirmed fault-code library (setup review lists it) |
| No fault on the HMI when the machine stops | alarm map not confirmed, or the collector's alarm node is not configured (`stats.alarms_raised`) |
| Collector stops with COLLECTOR_CONFIG_INVALID | its OPC UA user can write an alarm node: use a read-only user |
