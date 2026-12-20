# Set up a plant from zero

<!-- Generated from apps/web/features/help/admin-guide.ts by `npm run guide`. Edit that file, not this one. -->

This guide takes an admin from an empty account to a plant that shows real numbers and sends its first report. It reads from your plant and never writes to a controller, MES or CMMS. Screens show sample data.

## 1. Create the plant

Everything hangs off the plant: its lines, people and numbers.

Page: Plants (in the app at `/plants`)

1. Open Plants and choose Add plant.
2. Enter the plant's name and time zone.
3. Save; the plant appears in the list.

![Plants](img/plant.png)

Check: The plant is in the list and opens.

## 2. Add the lines

A line is where stops, work and numbers are counted.

Page: Plants and lines (in the app at `/lines`)

1. Open the plant and choose Add line.
2. Name it as the floor does.
3. Add its machines, or bring them in with Add data (step 4).

![Plants and lines](img/lines.png)

Check: Each line opens and lists its machines.

## 3. Invite people and set departments

People see the pages their department and level need.

Page: Settings: Team (in the app at `/settings/team`)

1. Open Settings, then Team, and choose Invite.
2. Enter each email and pick a role.
3. Open Org to import the org chart or add departments and reporting lines.

![Settings: Team](img/people.png)

Check: Everyone invited shows with a department and a manager.

## 4. Check permissions

Only admins change who can do what; every change is logged.

Page: Settings: Permissions (in the app at `/settings/permissions`)

1. Open Permissions and pick a page.
2. Read which departments and levels can open it.
3. Use Page access to widen a page; the change is written to the audit trail.

![Settings: Permissions](img/permissions.png)

Check: A test user in each department opens only what you expect.

## 5. Bring in your data

Machines, devices and history make the numbers real.

Page: Add data (in the app at `/add-data`)

1. Open Add data and choose what you have: a controller file, a list or an export.
2. Upload it and check the preview.
3. Confirm; nothing is written to your plant.

![Add data](img/data.png)

Check: The line shows its machines and no coverage warning you did not expect.

## 6. Connect live data

A live connection keeps the numbers current without uploads.

Page: Settings: Live connections (in the app at `/settings/integrations/connections`)

1. Open Live connections and choose Add.
2. Pick OPC UA, MQTT or a historian, and enter its address.
3. Test it; the connection only reads.

![Settings: Live connections](img/connections.png)

Check: The connection shows a recent data time.

## 7. Go live

The go-live list shows what is left before the first real downtime number.

Page: Go live (in the app at `/go-live`)

1. Open Go live and read the checklist.
2. Work each open step from the top.
3. Open Pilot ready for what a pilot still needs.

![Go live](img/go-live.png)

Check: Every step is done and the first downtime number is shown.

## 8. Send the first report

A scheduled report is how managers see the plant without opening the app.

Page: Reports: Schedules (in the app at `/reports/schedules`)

1. Open Reports and check the numbers and any coverage warning.
2. Open Schedules and pick the report, who gets it and when.
3. Save; the first one goes at the next time.

![Reports: Schedules](img/reports.png)

Check: The schedule is listed and the recipients are right.
