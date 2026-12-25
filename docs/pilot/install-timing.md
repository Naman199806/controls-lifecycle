# Install timing: from "yes" to first live data

Target: **under 3 hours of human time**, with nobody from us on site. This page separates what a script measures from what a person
has to be timed doing, because they are not the same number.

## 1. Machine time (measured by a script)

`services/collector/packaging/time-install.ps1` installs the MSI silently, checks the service account, the update task and that nothing
listens or has an inbound rule, configures against a name that does not resolve (nothing leaves the machine), runs the offline doctor,
starts the service, drops a synthetic export and waits for the collector's audit log to record it, runs the update check, then uninstalls and
checks that config is kept. It writes `install-timing.json`.

CI runs it on a `windows-latest` runner in the **Collector installer** workflow (`.github/workflows/collector-installer.yml`: every
week, on any change to the collector's packaging, or started by hand). The seconds per step are in the run's summary and in the
`collector-installer-<version>` artifact (`install-timing.json`).

| Step | Seconds on the CI runner |
|---|---|
| msi silent install | see the latest run |
| service registered, least privilege | see the latest run |
| update task registered | see the latest run |
| configure (url, folder, key from stdin) | see the latest run |
| doctor, offline checks | see the latest run |
| service start | see the latest run |
| outbound only: no listener, no inbound rule | see the latest run |
| first export seen (queued) | see the latest run |
| update check | see the latest run |
| silent uninstall, config kept | see the latest run |

No figure is written here until a run has produced it: copy the totals from the first green run of the workflow into this table, with
the runner image and date, and keep them up to date when the packaging changes. Machine time is expected to be a few minutes; the
afternoon is human time.

## 2. Human time (a budget, to be timed on a real install)

These are the steps a plant does itself. The budget is our estimate from the runbook; the first pilot install replaces each estimate with
a stopwatch figure. The go-live page ("Install in an afternoon") shows which of the six items are green, so the clock stops on real signals,
not on a tick.

| # | Step | Who | Budget | Done when |
|---|---|---|---|---|
| 1 | Get the API host and an `ingest:write` + `jobs:read` key from the tenant admin | Plant admin | 10 min | The key is in hand |
| 2 | Pick the host, create the outbound 443 rule to the API host, grant Read on the export folder (`docs/pilot/collector-install.md` sections 1 to 3) | Plant IT | 30 min | The IT checklist is signed off |
| 3 | Run the MSI, `collector configure`, `collector doctor`, `collector service start` | Controls engineer | 15 min | Doctor passes |
| 4 | Create the plant; import the line and machine list from Excel with the column preview | Controls engineer | 30 min | **Plant created** and **Lines and machines imported** are green |
| 5 | Import people from a CSV or an Entra export, check the preview, send the invites | Plant admin | 20 min | **People invited** is green |
| 6 | Save an export in the watched folder; watch the first values arrive | Controls engineer | 15 min | **Connection healthy** is green |
| 7 | Import the stop reasons the plant already uses; wait for or import the first stops | Controls engineer | 20 min | **First stop seen** is green |
| 8 | Choose the baseline window | Line owner | 15 min | **Baseline window chosen** is green |
| | **Total** | | **2 h 35 min** | Under the 3 h target with 25 min to spare |

Waiting is not human time: the first stop can take a shift to occur if no history is imported, and the baseline cannot be locked before it.
If no stop history is available the install is complete in the afternoon and the last two items turn green the next day.

## 3. What would blow the budget

- A corporate TLS inspection that the IT team has to configure an exemption for (troubleshooting table in the install guide): add a day of calendar
  time, not a day of work.
- The API key needing a ticket to the tenant admin: step 1 moves from minutes to however long that queue is.
- An asset list with no station column: step 4 doubles, because every machine needs a station before it can be imported.
