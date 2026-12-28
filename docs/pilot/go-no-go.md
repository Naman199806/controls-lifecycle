# Go or no-go for the first plant

One page: what must be true before a first plant connects. Each line links to its proof or is marked **Open**.
"Shown on a simulated plant" is exactly that: it proves the software and the steps, not a real plant. A linked
workflow is proof only while its latest run is green.

## The software and the steps

| Must be true | Status | Proof or what is missing |
|---|---|---|
| The pilot's steps work by clicking, from an empty company | Shown on a simulated plant | [the rehearsal](../../tests/rehearsal/journey.py), run by [rehearsal.yml](../../.github/workflows/rehearsal.yml) |
| Counts, downtime, OEE and the constraint equal what the plant did, or sit in a shown gap | Shown on a simulated plant | [the comparison](../../tests/rehearsal/reconcile.py), run by [rehearsal.yml](../../.github/workflows/rehearsal.yml) |
| A dropped or lost link loses nothing without saying so | Shown on a simulated plant | [rehearsal schedule](../../tests/rehearsal/plant.py), [bad-day drills](../../.github/workflows/chaos.yml) |
| The collector installs, updates, rolls back and uninstalls on Windows, behind a proxy that re-signs HTTPS | Shown in tests | [collector-installer.yml](../../.github/workflows/collector-installer.yml); GitHub's runner is sometimes lost in it ([issue 409](https://github.com/Naman199806/controls-lifecycle/issues/409), cause unknown) |
| Nothing writes to a PLC, MES or CMMS | Shown in tests | [security overview](security-overview.md) |
| One company cannot read another's data | Shown in tests | [security overview](security-overview.md), [tests](../../tests/security/test_exposure_and_logs.py) |
| The handover and weekly review say when time was not read | Shown on a simulated plant | [the rehearsal](../../tests/rehearsal/journey.py); what is still open is in the [rehearsal findings](rehearsal-findings.md) |
| A company can take its data out and have it deleted | Shown in tests | [tenant lifecycle](../../tests/e2e/test_tenant_lifecycle.py) |

## Only the founder can do these

| Must be true | Status | Proof or what is missing |
|---|---|---|
| Real release keys exist and are stored offline, so the collector accepts an update | Open | Make them: [collector release keys](../runbooks/collector-release-keys.md) |
| The installer is signed with a code-signing certificate | Open | Buy the certificate, then [sign](collector-signing.md). Today's builds are unsigned and Windows says so |
| The hosting is set up and its go-live doctor is green | Open | [go-live.md](../runbooks/go-live.md). Free plans sleep and have no backups a plant can rely on |
| A restore of the hosted database has been tried | Open | [restore.md](../runbooks/restore.md) |
| The phone screens were used on a real tablet and phone, with gloves, on the floor | Open | Only browser emulation so far |
| A person who reads Spanish has reviewed the Spanish text | Open | [spanish-review.csv](../spanish-review.csv): every line says not yet reviewed |
| The pilot agreement is signed | Open | [outline](pilot-agreement-outline.md); have a lawyer read it |
| It has run against a real plant's PLC and broker, with their controls engineer present | Open | Nothing here has ever been connected to a real plant |

## Stop the pilot if

- A number on a screen cannot be traced to the plant's own records, or differs from them outside a shown gap.
- IT finds anything listening on the plant PC, or anything that writes toward the plant.
