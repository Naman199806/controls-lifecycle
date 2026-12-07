# Web app shell

Next.js (App Router) + TypeScript + Tailwind. First screens for a plant controls engineer, running on mock data until the Ingest API (brief 04) and Supabase are wired in. No auth, no Supabase client yet.

## Run
```
cd apps/web
npm install
npm run dev      # http://localhost:3000
npm run build
npm run lint
```

## Config
| Env var | Effect |
|---|---|
| `NEXT_PUBLIC_INGEST_URL` | When set, uploads POST to `<url>/ingest/file`. When unset, any upload loads the mock controller. |
| `NEXT_PUBLIC_INGEST_API_KEY` | Optional `X-API-Key` header. Note `NEXT_PUBLIC_` values are visible in the browser: dev use only. |

The ingest API must allow CORS from the web origin.

## Pages
- `/` upload (drag-drop .L5X/.aml/.csv)
- `/installed-base` controller header + device table (sort, filter, inhibited-only, CSV export)
- `/devices/[id]` device detail (id = device name); lifecycle/risk panels are "coming soon"

The last result is kept in `sessionStorage`; with none, mock data (`lib/mock.ts`) is shown.
Types in `lib/types.ts` mirror the brief 04 response contract.
