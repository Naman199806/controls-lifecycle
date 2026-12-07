# 31 Web: sign-in and the plant hierarchy

Own: `apps/web/**` except generated `lib/api/schema.d.ts` (regenerate it only after brief 29 lands; until then
code against tasks/api-contract-v3.md with local types in `features/plants/types.ts`, marked TEMPORARY).

- Supabase Auth sign-in (email magic link + Google), session handling with @supabase/ssr; the API client sends
  `Authorization: Bearer <access_token>`. Env: NEXT_PUBLIC_SUPABASE_URL, NEXT_PUBLIC_SUPABASE_ANON_KEY. When unset,
  the app stays in mock mode (no login) exactly as today.
- Pages: /plants (list + create), /plants/[id] (lines, storerooms), /lines/[id] (machines + create with category
  picker), /machines/[id] (devices table, upload a controller file into this machine via /machines/{id}/ingest with
  job progress, coverage summary, replacement check panel reused from the device page).
- Breadcrumbs plant > line > machine; empty states that tell a first-time user what to do next.
- Mock data for the whole hierarchy so it demos offline. lint/build/check:api pass.
