# 15 Web v2: storeroom coverage, nameplate capture, copilot panel

Goal: make wave-2 capabilities visible. Follow `tasks/api-contract-v2.md` for types and calls;
fall back to mock data when `NEXT_PUBLIC_INGEST_URL` is unset (same pattern as v1).

Own: `apps/web/**`.

Requirements
- Types in `lib/types.ts` for StoreroomItem, Match, NameplateProposal, CopilotAnswer per the contract.
- Installed base page: "Upload storeroom CSV" -> calls /storeroom/import then /match; add a Spares
  column (exact = green "N in stock, bins", series_mismatch = amber "Series mismatch: has /B, not a valid
  spare", no_spare = red "No spare"); filter "only devices without spares"; summary counts.
- `/capture` page: take/upload a nameplate photo (input accept="image/*" capture="environment"),
  show the proposal as an editable form with per-field confidence (low < 0.6 highlighted), and
  "Add to installed base" (client state only for now). Clear "AI proposal - verify before saving" label.
- Copilot side panel on installed-base and device pages: chat box, answers with citations rendered as
  links to /devices/[name]; show "AI not configured" state on 503.
- Mock data for all of the above so the screens work offline.
- `npm run lint` and `npm run build` pass. Dense industrial UI, no marketing styling.
