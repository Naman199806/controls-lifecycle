# 46 Pilot onboarding kit (what a plant's IT and controls team need to say yes)

Own: `docs/pilot/**` (new). Documentation only; read the code to make every statement accurate. Cite file paths for
technical claims so they can be verified.

- `security-overview.md`: architecture diagram (mermaid), data flow (what leaves the plant: controller export files only;
  what never does), read-only guarantee (collector never connects to PLCs), encryption in transit/at rest, tenant isolation
  (RLS + tests), auth (SSO via Supabase, API keys hashed), logging (no file contents/tokens), AI data handling (which data is
  sent to the AI provider, opt-out: AI features can be disabled per tenant), data retention and deletion.
- `security-questionnaire.md`: answers to the ~40 most common vendor security questions (SIG Lite style), honest
  "not yet" where true (e.g. SOC 2 planned), each with the evidence path.
- `collector-install.md`: prerequisites, firewall rule (outbound 443 to the API host only), proxy config, service install,
  `collector doctor` checks, uninstall, troubleshooting table.
- `pilot-plan.md`: 30-day pilot: week-by-week activities, success criteria (installed base coverage %, spares gaps found,
  hours saved vs manual walkdown), roles, data needed from the plant, exit/deletion process.
- `one-pager.md`: plain-language product one-pager for a plant manager.
