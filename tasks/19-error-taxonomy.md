# 19 Error taxonomy across packages

Goal: every error anywhere has a stable code, so a bug can be traced from the UI to the line that
raised it. Non-breaking: existing exception class names stay, they gain codes.

Own: `packages/parser/src/parser/core/errors.py` (new), `docs/error-codes.md` (new), and the
exception class definitions (only those lines) in packages/parser, packages/rules, packages/ai.
Plus tests under each package's `tests/test_errors.py`. Do not touch services/ or apps/.

Requirements
- `AppError(Exception)`: `code: str` (class attr), `message`, `details: dict`, `retryable: bool`,
  `__str__` -> message. Export from `parser.core` and `parser` top level.
- Subclass mapping (keep names, add base + code), e.g. L5XParseError -> `PARSER_L5X_INVALID`,
  AMLParseError -> `PARSER_AML_INVALID`, GXParseError -> `PARSER_GX_INVALID`,
  StoreroomParseError -> `PARSER_STOREROOM_INVALID`, RuleDataError -> `RULES_DATA_INVALID`,
  ProviderConfigError/ConfigError -> `AI_PROVIDER_NOT_CONFIGURED`, StructuredOutputError ->
  `AI_OUTPUT_INVALID`, NameplateInputError -> `AI_INPUT_INVALID`, NameplateExtractionError ->
  `AI_EXTRACTION_FAILED`, provider transport errors -> `AI_PROVIDER_UNAVAILABLE` (retryable=True).
  Keep each class's existing base (e.g. ValueError) via multiple inheritance so callers that catch
  ValueError still work.
- `docs/error-codes.md`: table code | meaning | raised by | HTTP status suggestion | retryable | what to check.
- A test that walks every AppError subclass and asserts: unique code, code matches ^[A-Z]+(_[A-Z0-9]+)+$,
  documented in docs/error-codes.md.
- All existing tests must still pass (`pytest packages/*`, `pytest tests/e2e`, `lint-imports`).
