# Data request: what to send for a pilot, and how to export it

Send only what the pilot lines need. **Remove personal data before export** (section 8): we do not
need names, emails, phone numbers or employee IDs, and we would rather never receive them.

Every item is a file a person exports. We never connect to Maximo, SAP, Fiix, a PLC or any other
plant system. Upload through the web app (each import page shows a preview before anything is
saved), or send through the channel named in the pilot agreement.

## Checklist

| # | What | Who usually exports it | Format | Needed? |
|---|---|---|---|---|
| 1 | **Stop / downtime log** | MES admin, line supervisor, whoever keeps the stop sheet | CSV or Excel | **Yes**: the pilot line, the 30 days before kickoff and the pilot |
| 2 | Work-order history | Maintenance planner | CSV | **Yes**: last 12 to 24 months for the pilot line |
| 3 | Asset / equipment list | Maintenance planner, CMMS admin | CSV or Excel | **Yes**: the whole plant or the pilot area |
| 4 | PLC project exports | Controls engineer | `.L5X`, `.aml`, `.csv` | **Yes** for the pilot lines |
| 5 | Storeroom list | Storeroom lead | CSV | **Yes** |
| 6 | OEM manuals / spare-parts lists | Maintenance engineer | PDF, up to 25 MB each | For 3 to 5 critical machines with no PLC |
| 7 | Nameplate photos | Technician | JPEG / PNG / WebP | Optional, for gaps |

The numbered sections below follow this table.
## 1. Stop / downtime log

This is the file the pilot's main number comes from: **downtime minutes recovered per month**
(rule `impact-1`, method in `docs/impact-method.md`). We compare the 30 days before kickoff with the
first 30 days of the pilot, so we need the stops from both windows.

One row per stop. Required: **start time**, **end time or duration**, **machine** (or station) and
**reason** (fault code or text). Useful: stop type (planned or unplanned, kept as your log labels
it), line, shift, product.

- **From an MES:** the stop or downtime report for the line, exported to CSV or Excel.
- **From a line spreadsheet or a stop sheet:** send it as it is. Any CSV or Excel file with a start
  and an end (or a duration) per stop works.
- **If you have no stop log**, say so at kickoff. We then use the failure work orders from item 2
  and say on every number that we did.

**How the column mapping works.** You upload the file and see a preview before anything is saved.
Fixed rules propose which column is the start, the end, the duration, the machine and the reason,
from the headers and the values. A person confirms each proposal or fixes it, and a column the
rules cannot place is asked about, never guessed. Rows with no end time (or an end before the
start) are left out of every number and counted next to the result. At least 10 stops are needed
in each 30-day window; with fewer, we show both sides and no recovered number.

## 2. Work-order history

Required for the pilot line, last 12 to 24 months. It names the machine behind each stop, shows
repeat faults and is the fallback when there is no stop log. Export steps by system: "Work-order export steps" below.

## 3. Asset list from the CMMS

We need one row per asset. Required: the asset number. Useful: description, manufacturer, model,
serial number, location, parent asset, criticality, install year, asset type / class.

**IBM Maximo.** Assets application → filter to your site (and location, for a pilot area) → the
list's Download button, or a saved query exported to CSV. Include these `ASSET` fields:
`ASSETNUM`, `DESCRIPTION`, `MANUFACTURER`, `MODELNUM`, `SERIALNUM`, `LOCATION`, `PARENT`,
`PRIORITY`, `INSTALLDATE`, `ASSETTYPE`, `SITEID`.

**SAP PM.** Transaction `IE05` (or `IH08`) → select by plant / functional location → in the list,
choose a layout with: Equipment, Description of technical object, Manufacturer, Model number,
Manuf. serial no., Functional loc., Superord. equipment, ABC indicator, Construct. year, Object
type → List → Export → Spreadsheet. German column headers are fine.

**Fiix.** Assets → filter by site → Export to CSV with: Code, Name, Make, Model, Serial Number,
Location / Facility, Parent Asset, Priority, Year Installed, Asset Category.

**Any other system or a spreadsheet.** Any CSV or Excel file with the columns above works; you map
the columns on screen before import.

## 4. PLC project exports

Send exports, **never `.ACD`, `.ap*` or `.gxw` project files**, and no online connection is needed.

**Rockwell Studio 5000 (`.L5X`).** Open the project offline → File → Save As → type "Logix
Designer XML File (*.L5X)" → save. One file per controller.

**Siemens TIA Portal (`.aml`).** Open the project → Devices & networks → select the PLC station(s)
→ Tools → Export CAx data → save as `.aml`. TIA Portal V15 to V19 are supported.

**Mitsubishi GX Works2 (`.csv`).** Open the project → PLC Parameter → I/O Assignment → Export to
CSV (GX Works3: Module Configuration → export the module list to CSV). Shift-JIS files are fine.

If you want PLC exports picked up from a folder automatically, see `collector-install.md`.

## 5. Storeroom list

A CSV with at least **part / catalog number** and **quantity on hand**. Useful: bin location,
manufacturer, description, minimum quantity, unit cost. Headers like `Part No`, `Qty`, `Bin`,
`Mfr` are recognised. From Maximo: Inventory (`ITEMNUM`, `CURBAL`, `BINNUM`); from SAP: `MB52` or
`MMBE` export; from Fiix: Parts → Export.

## 6. OEM manuals and spare-parts lists

The PDF the machine builder supplied, especially the spare-parts or recommended-spares section.
Text PDFs work best; a scanned, image-only PDF has no text for us to read. Send manuals you
are allowed to share with a supplier under NDA; the pilot agreement covers confidentiality.

## Work-order export steps (for item 2)

Shows which equipment fails most. Required: work-order number and open date. Useful: close date,
asset number, part number used, failure / problem code, downtime, work type.

- **Maximo:** Work Order Tracking → filter by site and date → Download (`WONUM`, `REPORTDATE`,
  `ACTFINISH`, `ASSETNUM`, `FAILURECODE`, `DOWNTIME`, `WORKTYPE`).
- **SAP PM:** `IW39` (or `IW49`) → layout with Order, Order type, Created on, Actual finish,
  Equipment, Material, Damage code, Breakdown duration → Export → Spreadsheet.
- **Fiix:** Work Orders → filter → Export (Work Order Code, Date Created, Date Completed, Asset,
  Maintenance Type, Problem Code, Downtime Hours).

**Leave out** long-text / comments fields, `REPORTEDBY`, `OWNER`, `LEAD`, `SUPERVISOR`,
"Created by", "Assigned to" and similar columns.

## 7. Nameplate photos (optional)

A clear, straight-on photo of the rating plate, one per device. Make sure no people, badges or
screens with personal information are in the frame. Photos go to the AI nameplate reader only if
AI is on for your pilot (`security-overview.md`, section 6).

## 8. What to strip before sending

| Remove | Where it hides |
|---|---|
| People's names, user IDs, employee numbers | "Reported by", "Owner", "Lead", "Created by", "Changed by", "Assigned to", technician columns |
| Emails and phone numbers | Contact columns, vendor contact fields, long-text comments |
| Free-text comments | Work-order long descriptions, asset notes; they often name people |
| Cost centres and prices (if sensitive) | Optional to send; the risk report works without them |
| Passwords and secrets | PLC exports carry module IP addresses. If that is a concern, raise it before sending; we do not mask them today |
| Anything outside the pilot scope | Other sites, other plants |

If a file is sent with personal data by mistake, tell us; we delete it and confirm in writing.
