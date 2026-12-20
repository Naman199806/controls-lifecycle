# Exercise 5: add a webhook event

**Task.** Add the event `stop.closed` with the required fields `machine_id`, `started_at`, `ended_at`, `reason_code`.
Nothing else leaves the building: the builder already copies only the listed fields, so you only add the registry row.

**Why it matters.** A receiver trusts an event because its shape is fixed and its signature verifies. Adding a field
by accident would leak data; refusing unknown events keeps the list reviewable.

**Real code to read first:** `packages/store/src/store/notifications.py` (`_check_webhook`, channel configs),
`services/api/src/api/routes/notifications.py`, `docs/error-codes.md`.

**Check.** `make first-week N=5`. **Known answer.** `solution.py`.
