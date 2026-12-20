# objects: one card per noun

One job: hold one card for each durable thing the product is made of, grouped by how an editor asks about it.

## Inputs
- Reference (every run): `../_meta/schema.md`
- Reference (every run): `../_templates/object.md`

Do NOT load every cluster. Open the cluster's `_index.md`, then one card.

## Process
1. Pick the cluster: `plant-model` (who and where), `live-data` (what the plant sends), `work` (what people do), `numbers` (what we compute).
2. Open `<cluster>/_index.md`, then the one card.
3. After editing cards run `python -I map/_tools/index.py map/objects/<cluster>` from the repo root.

## Outputs
- `<cluster>/<slug>.md`, copied from the object template.

## Check
`python -I map/_tools/links.py .` from the repo root passes; every `verified` card names a date, a commit and citations.
