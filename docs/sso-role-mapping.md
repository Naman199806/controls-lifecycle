# SSO readiness: roles from identity-provider groups

No SSO build yet (sign-in policy is brief 111). This is the mapping to ask your IT team for, and the rule the code already has.

| Identity-provider group (example) | Role in Racklore |
|---|---|
| `Plant-Admins` | owner / admin (everything, incl. permissions and links) |
| `Plant-Managers` | plant manager |
| `Plant-Maintenance` | maintenance |
| `Line-Owners` | line owner |
| `Plant-Quality` | quality |
| `Plant-Controls` | controls |

Rules (`store.permissions.map_idp_groups`, unit-tested):
- Group names are matched case-insensitively against the plant's mapping; unmapped groups are ignored.
- A person in several mapped groups gets the **most privileged** role (admin, then manager, maintenance, line owner, quality, controls).
- A person in no mapped group keeps the default for their tenant role; nothing is guessed.
- The role is the persona today (`member_profile.persona`); with SSO the group claim would set it at sign-in. The matrix, team
  overrides and the audit trail work the same either way.

What to ask IT for: a `groups` claim in the OIDC/SAML token, the six group names above (or yours, which we map), and the session
lifetime you want (Settings > Permissions > Session timeout sets the plant's idle limit).
