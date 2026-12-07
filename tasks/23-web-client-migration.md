# 23 Web: use the generated API client everywhere; consistent errors and loading states

Own: `apps/web/**` except `apps/web/lib/api/schema.d.ts` (generated) and `apps/web/lib/api/client.ts`
(only extend it, do not change its existing exports' behaviour).

- Replace every direct fetch with `lib/api/client.ts` typed calls. Types come from `schema.d.ts`; delete
  hand-written duplicates in lib/types.ts where the generated type exists (keep UI-only types).
- Organize by feature: `features/{ingest,installed-base,storeroom,capture,copilot}/` (components + hooks);
  `app/` routes stay thin. `components/ui/` for shared primitives.
- One `ErrorNotice` component: shows error.message, error.code and request_id with a copy button (this is
  how a customer reports a bug to us). React error boundary per page.
- Loading and empty states for every async view. Mock mode unchanged when NEXT_PUBLIC_INGEST_URL is unset.
- `npm run lint`, `npm run build`, `npm run check:api` pass.
