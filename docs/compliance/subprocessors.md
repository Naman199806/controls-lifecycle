# Subprocessors

**On-site install:** none. All processing happens on the customer's server. If the site turns AI on, the
chosen AI provider (below) processes the text sent to it.

**Cloud service** (current staging/production stack, `docs/runbooks/deploy.md`):

| Subprocessor | Purpose | Data | Region |
|---|---|---|---|
| Supabase (Postgres, Auth, Storage) | database, sign-in, file storage | all tenant data | per project (US or EU) |
| Fly.io | API and worker hosting | data in transit and in memory | same region as the database |
| Upstash | job queue (Redis) | job ids and parameters, no file contents | same region |
| Vercel or Netlify | web app hosting | none at rest (static app + server rendering) | global edge |
| Anthropic or OpenAI (optional, per tenant) | AI proposals and explanations | the text of the request only | provider's API region |

Changes to this list are announced to customers before they take effect. AI providers are used through
their API terms (no training on API data).
