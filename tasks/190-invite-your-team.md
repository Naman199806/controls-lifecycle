# 190 Invite your team, each with the right role

Why: a pilot needs the line owner, maintenance lead and plant manager in, each landing on what they need (brief 183 roles).

Own: `app/invite/**`, `features/line-members/**`, the Team page in Settings, invite email templates under `docs/emails/` (text only), browser specs under your own names. API: reuse existing invite routes; if a field is missing (role, line), add it in an integration note, do not add routes.

1. Invite by email with role (Plant manager, Maintenance, Line owner) and line(s) preset; several at once (paste a list).
2. Accept page: who invited you, your role and line, one button. First login lands on that role's Home (brief 183's persona).
3. Team page: name, role, lines, status (invited, joined, active in last 7 days), resend and revoke.
4. Invite email text in `docs/emails/invite.md` (plain, short, no tracking pixels). The app never sends email in sample mode; online it uses the existing mail path only if one exists.
5. Tests first: specs for inviting two people with roles, the accept page landing on the right Home, resend and revoke.

Done means: web tests, tsc, lint, your specs and `home-by-role` pass, one file at a time with `--workers=1`. Normal PR. Report under 200 words.
