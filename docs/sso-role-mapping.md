# SSO readiness: jobs from identity-provider groups

A person's permissions come from their **job** (`member_profile.job`). Your identity provider can set it.

| Identity-provider group or SCIM role (example) | Job | Permission role on the permissions page |
|---|---|---|
| `Plant-Managers` | Manager | Manager |
| `Plant-Controls` | Controls | Controls |
| `Plant-Quality` | Quality | Quality |
| `Plant-Engineers` | Engineer | Supervisor or engineer |
| `Line-Owners`, `Plant-Supervisors` | Supervisor | Supervisor or engineer |
| `Plant-Maintenance`, `Plant-Technicians` | Technician | Technician |
| `Plant-Operators` | Operator | Operator |

The job's own name (`operator`, `quality`, ...) works too. Rules (`store.permissions.map_idp_groups`, unit-tested):
- Names are matched case-insensitively; unmapped names are ignored.
- Several matches: the **most privileged** wins (manager, controls, quality, engineer, supervisor, technician, operator).
- No match: no job from this list. A member without a job has floor work only; nothing is guessed.
- Owner and admin are never given by a group: an owner gives them in Racklore.

## SCIM
`PATCH /scim/v2/Users/{id}` with `roles` sets the job (`remove` takes it away). A list that names no job is refused (400).
It does not change which view the person sees. The SCIM endpoint is not switched on in every deployment
(`api/registry.py`); see [security/sso.md](security/sso.md). Reading groups from the sign-in token at SSO sign-in is not
built yet: ask for a `groups` claim so it can be.
