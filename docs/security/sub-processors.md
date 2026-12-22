# Sub-processors

**On-site install (`deploy/onprem/`): none.** All processing happens on your server. If you turn AI on, the
AI provider you choose processes the text sent to it, and nothing else leaves the server.

**Cloud service:**

| Sub-processor | Purpose | Data | Region | Config |
|---|---|---|---|---|
| Supabase | Postgres database, sign-in (Auth), file storage | all company data | the project's region (US or EU) | `docs/runbooks/deploy.md` |
| Fly.io | API and worker hosting | data in transit and in memory | same region as the database | `infra/fly/` |
| Upstash | job queue (Redis) | job ids and parameters, never file contents | same region | `docs/runbooks/deploy.md` |
| Vercel or Netlify | web app hosting | none at rest | global edge | `docs/runbooks/deploy.md` |
| Anthropic or OpenAI (optional; a company admin can turn AI off) | AI proposals and explanations | the text or photo of one request | provider's API region | `packages/ai/src/ai/core/config.py` |
| Your identity provider (Microsoft Entra ID, Okta or Google), only if you turn SSO on | sign-in | identity claims about your own users | yours | [sso.md](sso.md) |

AI providers are used under their API terms (no training on API data). We keep model name, token counts and
cost per call, never the prompt or the answer (`llm_call_log`). Changes to this list are announced to
customers before they take effect. Same list, compliance view: `docs/compliance/subprocessors.md`.
