# 96 Hands-free voice on the floor (multilingual)

Why: technicians have gloves on and a machine in front of them. Asking "what's E-104 on capper 2?" or logging "replaced the gripper pad" by voice makes Racklore usable at the machine.

Line-first rule (founder decision, Dec 8): every module works for ONE line by default (line picker, line-scoped data, line URLs under /lines/{id}/...). The plant view is only a roll-up of lines. Reuse brief 90 shared pieces: LineTabs, MachineTabs, PartAvailability, deep links; add your tab/links through Integration notes.

Own: `packages/ai/src/ai/features/voice/**` (new: intent parsing to existing actions, multilingual) + tests, `services/api/src/api/routes/voice.py` (new) + tests, `apps/web/features/voice/**` (new: push-to-talk component, transcript, confirm card), `apps/web/app/voice/**` (new: phone-first full-screen mode), `tests/e2e/test_voice.py`, `docs/voice.md`, `docs/screenshots/96/**`. No migration.

- **Speech**: browser speech recognition and speech synthesis where available (no audio stored by default); text fallback always. Languages: English, Spanish, Portuguese, Hindi, Vietnamese, Chinese (UI strings for the voice mode only; answers in the user's language).
- **Intents mapped to existing APIs**: ask about a fault code (troubleshoot), add an incident event (brief 88: check/tried/worked/didn't work/part used/measurement), hand over, open an incident, ask stock of a part (brief 90 availability), read the current fault (live). Anything that changes data shows a confirm card read back aloud before saving.
- **Push-to-talk** big button, works with gloves; noisy-floor tips; read-back of numbers digit by digit.
- Guardrails: same as troubleshoot (no bypass advice, LOTO reminder); refuses actions on machines outside the user's line access.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-20/21 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
