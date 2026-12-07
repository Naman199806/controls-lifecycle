# 08 Nameplate / label photo extractor

Goal: a technician photographs a nameplate or module label (PLC card, drive, servo press controller,
ultrasonic generator, coating gun controller) and we propose a structured device record.
This is the AI replacement for a manual panel walkdown.

Own: `services/ai/src/ai/nameplate.py`, `services/ai/tests/test_nameplate.py`,
`services/ai/tests/fixtures/nameplate_*`, `services/ai/evals/nameplate_golden.jsonl`.
Code against `ai.llm.LLMClient` and `ai.fake.FakeLLM` only. Do not import brief 07's files
(they are being written in parallel); do your own minimal JSON parsing + pydantic validation.

Requirements
- `extract_nameplate(llm, image_bytes, media_type, hint: str|None=None) -> NameplateProposal`.
  Fields: manufacturer, catalog_number (raw), catalog_number_normalized + series (via
  parser.normalize_catalog_number), product_type (plc_module, drive, servo_controller, hmi,
  ultrasonic_generator, power_supply, other), serial_number, firmware, voltage, current, frequency,
  date_code, confidence per field 0..1, overall confidence, unreadable_fields list, notes.
- Prompt must tell the model: transcribe only what is visible, never guess a catalog number,
  return null + low confidence when unsure. No compatibility or "safe to install" statements.
- Post-checks (deterministic): reject catalog numbers with characters impossible on labels, flag
  when manufacturer and catalog prefix disagree (e.g. "Siemens" with "1756-"), downgrade confidence.
- Images: max 10 MB, jpeg/png/webp only, else `NameplateInputError`.
- Tests with FakeLLM scripted JSON: clean Allen-Bradley card, Siemens S7-1500 module, blurry label
  (nulls + low confidence), manufacturer/prefix conflict flagged, malformed model JSON -> one retry
  then `NameplateExtractionError`.
- Golden set: 10 JSONL rows describing expected outputs (images referenced by filename; synthetic
  PNGs generated with Pillow in a test helper are fine; do not download photos).
