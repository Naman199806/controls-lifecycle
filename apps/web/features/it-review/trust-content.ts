/** What the public /trust page says (brief 276). Every line has a document in docs/security behind it; a test keeps the
 *  sub-processor list and the downloads equal to those documents. Nothing here is a claim the code does not back. */

export interface TrustPoint { title: string; text: string; doc: string }

export const SUMMARY: TrustPoint[] = [
  { title: "Read-only toward your plant", text: "Nothing we build writes to a PLC, robot, HMI, MES or CMMS. The collector refuses to run with an account that could write, and tests fail if a write path appears.", doc: "read-only.md" },
  { title: "Outbound-only from your network", text: "The collector connects out over HTTPS (443) and listens on no port. No inbound rule into your OT network is needed.", doc: "ot-network-fit.md" },
  { title: "Your data stays yours", text: "Each company's rows are separated by database row-level security. Export everything as CSV and Parquet at any time; deleting takes two admins and a 7-day hold, and ends with a signed certificate.", doc: "retention-and-deletion.md" },
  { title: "Sign-in your IT controls", text: "Single sign-on with Microsoft Entra ID or Google Workspace over OpenID Connect. SAML is checked only against a mock identity provider. A person removed in your identity provider loses access within 5 minutes.", doc: "sso.md" },
  { title: "Encrypted and audited", text: "TLS for every connection, encryption at rest, and an append-only audit trail you can export.", doc: "encryption.md" },
  { title: "On-site option", text: "Run the whole stack on one server in your plant with no internet connection. AI is off unless you turn it on.", doc: "README.md" },
  { title: "Honest about gaps", text: "Anything not true today is marked planned with a date. We hold no SOC 2 or ISO 27001 report yet.", doc: "controls-mapping.md" },
];

export interface SubProcessor { name: string; purpose: string; data: string; region: string }

export const SUB_PROCESSORS: SubProcessor[] = [
  { name: "Supabase", purpose: "Database, sign-in, file storage", data: "All company data", region: "The project's region (US or EU)" },
  { name: "Fly.io", purpose: "API and worker hosting", data: "Data in transit and in memory", region: "Same region as the database" },
  { name: "Upstash", purpose: "Job queue", data: "Job ids and parameters, never file contents", region: "Same region" },
  { name: "Vercel or Netlify", purpose: "Web app hosting", data: "None at rest", region: "Global edge" },
  { name: "Anthropic or OpenAI", purpose: "AI proposals and explanations; an admin can turn AI off for the company", data: "The text or photo of one request", region: "The provider's API region" },
];

export const ON_SITE_NOTE = "On-site install: no sub-processors. Changes to this list are announced before they take effect.";

export interface PackFile { file: string; title: string; about: string }

/** Downloadable pack: files under docs/security, served at /trust-pack/<file> (copied by copy-pack.mjs at build). */
export const PACK: PackFile[] = [
  { file: "README.md", title: "Start here", about: "What the pack covers and what is planned" },
  { file: "data-flow.md", title: "Data flow", about: "Diagram of what moves where, and who opens each connection" },
  { file: "data-inventory.md", title: "Data inventory", about: "What is stored, where, and for how long" },
  { file: "encryption.md", title: "Encryption", about: "In transit and at rest" },
  { file: "sso.md", title: "Single sign-on and deprovisioning", about: "SAML, OIDC, SCIM" },
  { file: "read-only.md", title: "Read-only proof", about: "How each connector is built so it cannot write" },
  { file: "ot-network-fit.md", title: "OT network fit", about: "Purdue diagrams, firewall rules, read-only accounts" },
  { file: "controls-mapping.md", title: "IEC 62443 and NIST CSF mapping", about: "Each control met or planned, with dates" },
  { file: "asvs.md", title: "OWASP ASVS level 2 self-check", about: "Each requirement pass, partial or n/a, with the evidence" },
  { file: "retention-and-deletion.md", title: "Retention, export, deletion", about: "Your data out, then gone" },
  { file: "runbook-export-delete.md", title: "Export and delete runbook", about: "Step by step for operators" },
  { file: "incident-response.md", title: "Incident response", about: "Severities and notification times" },
  { file: "sub-processors.md", title: "Sub-processors", about: "Who else touches your data" },
];

export const PREFLIGHT = { file: "preflight/README.md", title: "Collector pre-flight tool", about: "Check a host before install; sends no plant data" };
