# 05 Web app shell (Next.js, mock data)

Goal: the first screens a plant controls engineer sees. Runs with mock data now; swaps to the
Ingest API (brief 04) and Supabase later.

Own: everything under `apps/web/`.

Requirements
- Next.js (App Router) + TypeScript + Tailwind. `npm run dev`, `npm run build`, `npm run lint` all pass.
- Pages: `/` upload page (drag-drop .L5X/.aml/.csv; posts to `NEXT_PUBLIC_INGEST_URL/ingest/file`
  when set, otherwise loads mock result), `/installed-base` table (controller header, devices with
  catalog number, series, firmware, slot/address, inhibited flag; sort + filter + CSV export),
  `/devices/[id]` detail stub with placeholder lifecycle/risk panels marked "coming soon".
- Types in `apps/web/lib/types.ts` mirror the API contract in brief 04 (source_type, controller,
  devices[], warnings[]). Mock data = the sample controller (Filler_Line3, 1756-L61 fw 20.011,
  ENBT, IB16, OB16E inhibited, PowerFlex at 192.168.1.50).
- Plain, dense, industrial UI: readable tables, no marketing hero, works at 1366px wide.
- No auth yet, no Supabase client yet. README with run steps.
