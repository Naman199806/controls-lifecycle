# Voice on the floor (brief 96)

Hands-free use at the machine: ask what a fault code means, what is wrong right now, whether a part is on the
shelf, or log what you just did, by voice or by typing, in English, Spanish, Portuguese, Hindi, Vietnamese or
Chinese. Voice mode works on one line at a time (`/voice` -> pick the line -> `/voice/{lineId}`).

## How it works

```
browser speech recognition ──text──▶ POST /lines/{id}/voice ──▶ fixed rules (ai.features.voice)
                                                     │                 └─ model fallback (optional, proposes only)
                                                     ├─ read intents: answered now from existing data
                                                     └─ write intents: a confirm card (no write)
confirm card ──read aloud──▶ person says / taps Confirm ──▶ existing endpoints: POST /incidents, POST /incidents/{id}/events
```

* **Speech stays in the browser.** The Web Speech API turns speech into text and reads replies aloud. The API
  receives only the words. No audio is sent or stored. Where the browser has no speech recognition, the text box
  does everything the button does.
* **Fixed rules pick the intent** (`packages/ai/src/ai/features/voice`): word lists per language (`lexicon.py`),
  machine names matched among the line's machines (spoken numbers too: "capper two"), fault codes ("E-104",
  "e 104", "fault 104"), catalog numbers and readings ("6,2 bar"). The same words always pick the same action.
* **A model only proposes** when the rules did not understand (`propose.py`, `ai:use` scope). Its proposal keeps
  only what was said: the machine must be one of the line's, and a code, catalog number or reading must appear in
  the words. The reply is labelled "AI suggestion · needs review". With no provider, the person is asked to say it
  again.

## Intents and the API each maps to

| Intent | Example | Existing API / data | Writes? |
|---|---|---|---|
| `ask_fault` | "What's E-104 on capper 2?" | confirmed fault-code library (brief 73), cited page | no |
| `current_fault` | "Why is capper 2 down?" | live machine state (brief 86) | no |
| `ask_stock` | "Do we have a 22F-D013N104?" | part availability (brief 90): shelf, bin, lead time | no |
| `open_incident` | "Open an incident on capper 2 for E-104" | `POST /incidents` (brief 88) | after Confirm |
| `log_event` | "Replaced the gripper pad, didn't work" | `POST /incidents/{id}/events` (check, tried + worked / didn't work, part used, measurement) | after Confirm |
| `handover` | "Hand over to Raj: waiting on the pump" | `POST /incidents/{id}/events` kind `handover` | after Confirm |

A step logged on a machine with no open incident gets a card that opens one first (two calls; the second uses the
id the first returns).

## Confirm cards

Anything that changes data comes back as a card: what will be saved, one fact per line, read back aloud. Numbers,
fault codes and catalog numbers are read **digit by digit** ("E dash one zero four"), because "thirteen" and
"thirty" sound alike on a noisy floor and one wrong digit in a catalog number is a wrong part. The client sends the
card's calls only after Confirm (tap, or say "confirm", "confirmar", "xác nhận", "确认"...). Cancel saves nothing.
The card may only call the two incident endpoints above (`allowedCall` in `features/voice/logic.ts`).

## Guardrails (same as troubleshoot)

* Asking to bypass, jumper or defeat a guard, interlock or safety circuit is refused in every voice language,
  before anything is looked up (OSHA 29 CFR 1910.212; ISO 13849-1). Troubleshoot's English screen runs too.
* Asking to write to a controller (download, force, change a setpoint, parameter or logic) is refused: read-only
  toward PLCs, drives and robots.
* Fault answers and logged hands-on steps carry the lockout/tagout reminder (OSHA 29 CFR 1910.147).
* **Line access:** only machines of the line in the URL are acted on. Naming a machine of another line is refused
  ("Labeler 3 is not on Filler line 1"); a `machine_id` from another line is 403; another tenant's line is 404 (RLS).
* Voice never says a part is compatible or safe to install; stock answers end with "A rule verdict decides any
  replacement."

## Languages

UI strings for voice mode are in `apps/web/features/voice/i18n.ts`; spoken replies in
`packages/ai/src/ai/features/voice/speech.py` (`TEMPLATES`). Tests check every key has all six languages. Data on
file (machine names, fault-table text from a manual, storeroom names) is shown as written. To add a phrase, add it
folded (lower case, no Latin accents) to `lexicon.py` and a case to `packages/ai/tests/test_voice.py`.

## Noisy floor tips (shown in the app)

Hold the phone close and speak across the mic; say codes one character at a time; check the read-back before you
confirm; if it is too loud, type.

## Files

* `packages/ai/src/ai/features/voice/` rules, read-back, guard, model fallback; tests `packages/ai/tests/test_voice.py`
* `services/api/src/api/routes/voice.py`; tests `services/api/tests/test_voice_routes.py`
* `apps/web/features/voice/`, `apps/web/app/voice/`; offline replies generated by `features/voice/demo-data.gen.py`
* e2e `tests/e2e/test_voice.py` (real Postgres; skips without one)

# Writing voice (brief 193)

How every button, empty state and error in the app is written. One voice, so the product reads as one thing.

## Rules

1. **Plain words.** Say "use", not "utilise". Say "fault", not "anomaly event". No jargon the person did not use first.
2. **Short sentences.** One idea each. About 15 words or fewer.
3. **Verbs on buttons.** "Add a stop log", "Save", "Send invite". Never "Submit", "OK" or "Yes" alone.
4. **Numbers with units.** "12 days", "35 min", "4.2 bar". Never a bare number where a unit exists.
5. **No blame in errors.** Say what happened, then what to do, and keep what the person typed.
   "That date is after today. Pick a date on or before today." not "Invalid date."
6. **No codes or stack traces** on screen. Codes and request ids go in "Copy details" for support.
7. **Empty states** say what will appear here and the one thing to do next.
8. **Links say where they go.** "Open the stop log", not "Click here".

## Banned phrases

The unit test `apps/web/features/nudges/voice-scan.test.ts` reads this list and fails when a component uses one.

<!-- banned:start -->
- `Oops`
- `Something went wrong`
- `Click here`
- `Invalid`
- `is invalid`
- `invalid or`
- `Whoops`
<!-- banned:end -->
