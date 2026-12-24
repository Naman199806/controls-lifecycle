# A pilot's first day, by clicking (brief 325)

**All data here is sample data**: the invented "Sample Juice Co." plant from `scripts/sample_plant/`.

The journey is `tests/browser/specs/stack/z-from-zero.stack.ts`. It runs on the real stack (web, API, inline worker
code, Postgres with RLS) with a stand-in for Supabase sign-in, starting from a company that does not exist yet. A
production admin on a 1440x900 desktop does everything; then an operator on a 390x844 phone does the floor part and
sees the trimmed machine card (live state and identity only). Screens are compared with the sample plant's
`truth.json`: machine names, file row counts and at least one value from every file kind.

Run it: `python tests/stack/stack.py run --database-url <empty database> z-from-zero`

## Clicks and time per step

- **Clicks**: presses, list choices, file picks, and opening a mailed or copied link. Typing is not counted.
- **Opened by address**: screens the script reaches by URL. A person needs at least one more click for each.
- **Seconds**: what the script took on one Windows laptop, mostly waiting for the app. A person is slower. It is a
  way to compare steps, not a promise to a customer.

| # | Who | Step | Clicks | Opened by address | Seconds |
|---|-----|------|--------|-------------------|---------|
| 1 | Admin, desktop | Sign in | 2 | 1 | 12 |
| 2 | Admin, desktop | Create the company, plant and line | 3 | 0 | 3 |
| 3 | Admin, desktop | Add the five machines | 9 | 2 | 16 |
| 4 | Admin, desktop | Import the stop log (MES downtime) | 2 | 1 | 6 |
| 5 | Admin, desktop | Import production counts (MES) | 2 | 1 | 5 |
| 6 | Admin, desktop | Import work orders and match their assets | 10 | 1 | 9 |
| 7 | Admin, desktop | Import the asset register | 2 | 1 | 5 |
| 8 | Admin, desktop | Upload the Rockwell project (L5X) | 3 | 1 | 6 |
| 9 | Admin, desktop | Upload the Siemens project (AML) | 3 | 1 | 6 |
| 10 | Admin, desktop | Upload the Mitsubishi module list (CSV) | 3 | 1 | 6 |
| 11 | Admin, desktop | Upload the robot backups | 3 | 2 | 15 |
| 12 | Admin, desktop | Import the storeroom list | 1 | 1 | 5 |
| 13 | Admin, desktop | Read the manual and confirm its fault codes | 5 | 2 | 13 |
| 14 | Admin, desktop | Import the HMI alarm list and log, confirm the alarms | 3 | 1 | 5 |
| 15 | Admin, desktop | Import the PM task list | 1 | 1 | 8 |
| 16 | Admin, desktop | Import process data | 1 | 1 | 10 |
| 17 | Admin, desktop | Upload the Filler's 3D model | 1 | 1 | 14 |
| 18 | Admin, desktop | Draw the line from the floor plan and publish | 5 | 1 | 15 |
| 19 | Admin, desktop | Import the plant's floor plan | 5 | 1 | 9 |
| 20 | Admin, desktop | Open a machine card | 1 | 1 | 7 |
| 21 | Admin, desktop | Log a stop and its fix | 6 | 1 | 11 |
| 22 | Admin, desktop | Open the shift handover | 2 | 1 | 9 |
| 23 | Admin, desktop | Open the pilot report and start the pilot | 1 | 1 | 6 |
| 24 | Admin, desktop | Invite the operator with their job and line | 4 | 1 | 2 |
| 25 | Operator, phone | Sign in from the invite and join | 3 | 1 | 4 |
| 26 | Admin, desktop | See the operator by name, on the line | 0 | 2 | 4 |
| 27 | Operator, phone | Open a machine card | 1 | 1 | 6 |
| 28 | Operator, phone | Log a stop and its fix | 6 | 1 | 11 |
| 29 | Operator, phone | Open the shift handover | 0 | 1 | 6 |

Admin: 78 clicks, 28 screens by address, 206 s.
Operator: 10 clicks, 4 screens by address, 26 s.
Rows 24 to 26 were measured again for brief 330, the others are from brief 325.

## Where the next step was not obvious, and fixed here

| What a person met | Now |
|---|---|
| After creating a company, every screen answered "signed out": a self-signed-up account has no company in its token. | The API takes the company from the membership table. |
| "Add a machine" on an empty Equipment tab did nothing visible. | It opens the form. |
| On a machine with no devices, the robot file upload was inside a closed section. | The section is open. |
| KPIs after importing last month's stops: "no data", with no hint why. | It names the period and suggests a longer one. |
| Installed base of an empty company showed a sample project's parts. | It shows nothing until you upload. |
| Work orders naming asset IDs did not match machines that carry those IDs. | An exact asset ID matches first. |
| 28 unmatched work orders, four assets, one choice per order. | One choice covers every order for that asset. |
| "Match machine" and "Import work orders" led to the ticket list. | They lead to the work-order import and its review list. |
| Each page load sent about 25 requests without the sign-in token. | The token is registered before the first request. |
| The person who made the company was "Invited user", also on the invite they sent. | Your own name and email show. |
| The invite had no "Operator": invite first, then add the person to the line. | The invite says the job and line in one step (brief 330). |
| A newly joined operator's home page showed the six-file import checklist. | Their line, the current stop and the handover. |
| The company owner saw "This page is usually used by Maintenance" on floor screens. | The owner never sees it. |
| Other members showed as "Invited user". | Members show by name; only a pending invite says "Invited user". |
| The asset register defaulted to a new plant called "Asset register". | With one plant, it imports into that plant. |

## Still not obvious (listed, not fixed)

1. The asset register makes a second line, `LINE3`, next to the line already there: its location name is not the
   line's name, and there is no way to say they are the same. Its PLC and drive rows also become "machines". The
   journey therefore imports work orders first (the app's own checklist order) and matches the four assets by hand.
2. The line must be called exactly what the files call it ("Juice line 3"). Otherwise MES rows "match no machine or
   line" without naming the line they expected, and the plant plan does not match it by itself.
3. The five machines are typed in one at a time. The floor plan names them but cannot create them.
4. "Upload storeroom CSV" on Installed base only reads the file for that screen: nothing is saved. The pilot page's
   "Spares list" card saves it. Spare parts has paste only.
5. Installed base does not list the PLC devices already stored from uploads.
6. Fault codes from a manual are uploaded on Troubleshoot (not on Manuals), then confirmed in Review.
7. Robot files are uploaded on each machine's page, PM tasks on a machine's PM tasks tab, alarm files under HMI
   setup. Nothing on the first screen leads to the last two.
