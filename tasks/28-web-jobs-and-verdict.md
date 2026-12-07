# 28 Web: async uploads with progress, verdict panel, machine grouping

Own: `apps/web/**` except generated `lib/api/schema.d.ts`.

- Uploads (controller files, nameplate photos) go through `POST /jobs/*` and poll `GET /jobs/{id}` with
  backoff (1s -> 5s, stop at 2 min) showing queued/running/succeeded/failed; failed shows ErrorNotice with
  code + request_id. Keep the synchronous path as fallback when /jobs returns 404 (older API).
- Device page: "Check a replacement" panel: candidate catalog number / series / firmware -> `POST /verdict`;
  show result badge (compatible / not compatible / needs review), reasons, and citations as links. Copy says
  verdicts come from cited rules, not AI.
- Installed base grouped by machine (client-side for now: group by controller/parent; machine model comes with
  the store package), with per-machine spare coverage summary.
- Mock mode keeps working offline for all of the above. `npm run lint`, `build`, `check:api` pass.
