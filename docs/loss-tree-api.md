# Loss tree and fault map: how to read them (brief 213)

For brief 211 (stop reasons at the machine) and anything else that needs the plant's reasons. Import from the store
package top level: `from store import loss_tree`. All functions take a `TenantSession` and a `plant_id` (UUID), only read,
and never create a tree: a plant that has not made one gets `exists: False` and empty lists.

| Function | Returns |
|---|---|
| `loss_tree.read_tree(s, plant_id)` | `{exists, version, sample, live, source, nodes, reasons, big_losses, rules_source}` |
| `loss_tree.read_fault_map(s, plant_id)` | list of `{code, code_key, reason_id, reason_label, big_loss, machine_id, machine_name, model, source}` |
| `loss_tree.suggest_reason(s, plant_id, machine_id, fault_code)` | `{reason_id, label, name, big_loss, fault_code, scope, source: "fault_map"}` or `None` |
| `loss_tree.roll_up(s, plant_id)` | `{reason_id: big_loss}`; retired reasons count under the leaf they were retired into |
| `loss_tree.stops(s, plant_id, days=90)` | the plant's stops as `loss_tree_rules.Stop` roll-up inputs |

**`reasons`** is the list for pickers: the active leaves in tree order, each
`{id, path: [names], label: "Minor stop › Infeed › Jam at infeed", big_loss, big_loss_label, excluded_from_availability}`.
Show the top six most used first (211 owns usage counts), then search over `label`.

**Store the reason id**, never the name: a rename keeps the id, and a retired reason maps its history to another leaf.
Write the id on the stop as `downtime_event.reason_code` (when the code is a loss-tree id it is a reason, otherwise it is a
PLC fault code) or keep your own column; `loss_tree_rules.classify` reads a recorded reason as an id or as a path in the
reason text, then falls back to the fault map.

**Suggestion rule** (fixed, no AI): the machine's own map line for the fault code, else its model's line (the model comes from
the machine record, brief 197). Codes compare without case, spaces or leading zeros (`F021` = `f21`). Show it as
"Suggested: Jam at infeed (fault F21)" and let the operator confirm. If `suggest_reason` returns `None`, fall back to your own
second rule (same reason as the last stop with the same fault within an hour).

**Pure helpers** (no database) in `store.loss_tree_rules`: `reason_view(nodes)`, `resolve_fault(code, machine_id=, model=, entries=)`,
`classify(Stop, nodes, entries)`, `minutes_by_loss(stops, nodes, entries)`, `code_key(code)`.

**HTTP** (all under `/plants/{plant_id}/loss-tree`): `GET ""` (tree + overview), `GET /reasons` (the picker list),
`GET /fault-map`, `GET /fault-map/suggest?machine_id=&fault_code=`.

**After go-live** the tree and map change only through an approved change request, so the reasons list can change under
you: re-read it when the floor app syncs, and keep showing a retired reason's label on old stops (it still resolves).
