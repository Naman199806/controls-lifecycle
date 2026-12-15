/** Browser demo of the loss tree and fault map (brief 213): same shapes as services/api routes/loss_tree.py, held in memory for the
 *  tab. A compact copy of the server's rules so the demo behaves the same way; the real rules are store.loss_tree_rules. */
import { BIG_LOSS_LABEL, BIG_LOSS_ORDER, newId, rows as layout } from "./logic";
import type { Change, Candidate, MapCsv, MapLine, MapOp, NodeIn, Overview, Preview, Reason, Suggest, Tree, TreeNode, Unmapped } from "./types";

const FACTOR: Record<string, "availability" | "performance" | "quality" | "excluded"> = {
  breakdowns: "availability", setup_changeover: "availability", minor_stops: "availability", speed_loss: "performance",
  startup_rejects: "quality", production_rejects: "quality", planned_stop: "excluded",
};
const HINT: Record<string, string> = {
  breakdowns: "Equipment failure: the machine stops and needs a repair.", setup_changeover: "Product change, adjustment and warm-up.",
  minor_stops: "Short stops a person clears in a moment.", speed_loss: "Running below the rated speed.", startup_rejects: "Scrap while the machine settles after a start.",
  production_rejects: "Scrap during steady running.", planned_stop: "Breaks, planned maintenance: excluded from availability.",
};
const SAMPLE: [string, string][] = [
  ["Breakdown > Filler > Valve or seal failure", "breakdowns"], ["Breakdown > Filler > Drive or motor fault", "breakdowns"], ["Breakdown > Conveyor > Motor or gearbox", "breakdowns"],
  ["Setup > Changeover > Format change", "setup_changeover"], ["Setup > Changeover > Cleaning", "setup_changeover"], ["Minor stop > Infeed > Jam at infeed", "minor_stops"],
  ["Minor stop > Infeed > Blocked sensor", "minor_stops"], ["Speed > Running slow > Operator set slow", "speed_loss"], ["Reject > Startup > Scrap after start", "startup_rejects"],
  ["Reject > Production > Out of spec", "production_rejects"], ["Planned > Breaks > Shift break", "planned_stop"],
];
const MACHINES = [{ id: "m-filler", name: "Filler 2", model: "Filler X1" }, { id: "m-capper", name: "Capper 2", model: "Capper Z" }];
const STOPS = [{ machine: "m-filler", code: "F30", minutes: 90 }, { machine: "m-filler", code: "F21", minutes: 30 }, { machine: "m-filler", code: "F21", minutes: 20 },
  { machine: "m-capper", code: "F07", minutes: 10 }, { machine: "m-capper", code: "F31", minutes: 5 }];
const RECORD_CODES = [{ code: "F44", meaning: "Low glue level", usual_fix: "Refill the hot-melt tank", machine: "m-capper" }];
export const MOCK_PLANT = "mock-plant";
const TEAMS = [{ id: "t-prod", name: "Production" }, { id: "t-qual", name: "Quality" }];

interface Db { nodes: NodeIn[] | null; version: number; sample: boolean; live: boolean; map: MapLine[]; changes: Change[]; seq: number }
const db: Db = { nodes: null, version: 0, sample: false, live: false, map: [], changes: [], seq: 0 };

export const codeKey = (c: string): string => { const x = c.replace(/\s+/g, "").toLowerCase(); const m = /^([a-z\-_.]*)0*(\d+)$/.exec(x); return m ? m[1] + m[2] : x; };
const key = (s: string) => s.trim().replace(/\s+/g, " ").toLowerCase();
const pause = () => new Promise<void>((r) => setTimeout(r, 60));
const fail = (message: string, status = 422): never => { throw Object.assign(new Error(message), { status, detail: message }); };

function build(paths: [string[], string][], existing: NodeIn[] = []): NodeIn[] {
  const nodes = existing.map((n) => ({ ...n }));
  for (const [names, big] of paths) {
    let parent: string | null = null;
    for (const raw of names) {
      const name = raw.trim().replace(/\s+/g, " ");
      let hit = nodes.find((n) => (n.parent_id ?? null) === parent && key(n.name) === key(name));
      if (!hit) { hit = { id: newId(), parent_id: parent, name, big_loss: null, retired_into: null }; nodes.push(hit); }
      parent = hit.id;
    }
    const leaf = nodes.find((n) => n.id === parent); if (leaf) leaf.big_loss = big as NodeIn["big_loss"];
  }
  return nodes;
}

function validate(input: readonly NodeIn[], previous: readonly NodeIn[] | null): NodeIn[] {
  const by = new Map<string, NodeIn>();
  for (const n of input) {
    if (!n.name.trim() || n.name.length > 80) fail("A reason name is 1 to 80 characters.");
    if (by.has(n.id)) fail("Two reasons share an id.");
    by.set(n.id, { ...n, name: n.name.trim().replace(/\s+/g, " ") });
  }
  const list = [...by.values()];
  const kids = new Set(list.map((n) => n.parent_id).filter(Boolean));
  const seen = new Set<string>();
  for (const n of list) {
    if (n.parent_id && !by.has(n.parent_id)) fail(`“${n.name}” sits under a reason that does not exist.`);
    let d = 1; for (let c = n; c.parent_id && d < 9; c = by.get(c.parent_id)!) d++;
    if (d > 3) fail(`“${n.name}” is deeper than 3 levels.`);
    const k = `${n.parent_id}|${key(n.name)}`; if (seen.has(k)) fail(`Two reasons here are called “${n.name}”.`); seen.add(k);
    const leaf = !kids.has(n.id);
    if (leaf && !n.big_loss) fail(`“${n.name}” needs one of the six big losses (or planned stops).`);
    if (!leaf && n.big_loss) fail(`“${n.name}” has reasons under it, so the big loss is set on those.`);
    if (n.retired_into) { const t = by.get(n.retired_into); if (!t || t.retired_into || kids.has(t.id) || t.id === n.id) fail(`“${n.name}” is retired into a reason that is not an active leaf.`); }
  }
  const dropped = (previous ?? []).filter((p) => !by.has(p.id));
  if (dropped.length) fail(`Reasons are retired, never deleted, so history keeps its reason: ${dropped.slice(0, 5).map((d) => d.name).join(", ")}.`);
  return list;
}

const leafOf = (id: string | null | undefined, nodes: readonly NodeIn[]): NodeIn | null => {
  let n = nodes.find((x) => x.id === id) ?? null;
  for (let i = 0; i < 5 && n; i++) { if (n.retired_into) { n = nodes.find((x) => x.id === n!.retired_into) ?? null; continue; } return n.big_loss ? n : null; }
  return null;
};
const pathNames = (id: string, nodes: readonly NodeIn[]): string[] => { const out: string[] = []; for (let c = nodes.find((n) => n.id === id); c; c = nodes.find((n) => n.id === c!.parent_id)) out.unshift(c.name); return out; };
const activeLeaves = (nodes: readonly NodeIn[]) => layout(nodes).filter((r) => r.leaf && !r.retired_into);

function treeOut(): Tree {
  const nodes = db.nodes ?? [];
  const lay = layout(nodes);
  const reasons: Reason[] = activeLeaves(nodes).map((r) => ({ id: r.id, path: pathNames(r.id, nodes), label: pathNames(r.id, nodes).join(" › "), big_loss: r.big_loss as Reason["big_loss"], big_loss_label: BIG_LOSS_LABEL[r.big_loss as string], excluded_from_availability: r.big_loss === "planned_stop" }));
  return {
    plant_id: MOCK_PLANT, exists: db.nodes !== null, version: db.version, source: db.nodes ? (db.sample ? "sample" : "editor") : null, sample: db.sample, live: db.live, live_at: db.live ? new Date().toISOString() : null,
    nodes: lay.map((r): TreeNode => ({ id: r.id, parent_id: r.parent_id ?? null, name: r.name, big_loss: r.big_loss ?? null, retired_into: r.retired_into ?? null, path: pathNames(r.id, nodes), depth: r.depth, leaf: r.leaf })),
    reasons, big_losses: BIG_LOSS_ORDER.map((k) => ({ key: k, label: BIG_LOSS_LABEL[k], hint: HINT[k], factor: FACTOR[k] })),
    rules_source: "Six big losses of Total Productive Maintenance (Nakajima, 1988; JIPM); planned stops are excluded from availability (ISO 22400-2:2014).", updated_at: db.nodes ? new Date().toISOString() : null,
  };
}

function mapLine(code: string, reason: string, machine: string | null, model: string | null, source = "manual"): MapLine {
  const nodes = db.nodes ?? []; const leaf = leafOf(reason, nodes); const m = MACHINES.find((x) => x.id === machine);
  return { id: null, code, code_key: codeKey(code), reason_id: leaf?.id ?? reason, reason_label: leaf ? pathNames(leaf.id, nodes).join(" › ") : null, big_loss: (leaf?.big_loss ?? null) as MapLine["big_loss"], machine_id: machine, machine_name: m?.name ?? null, model: model ? key(model) : null, model_label: model, source };
}
const scope = (l: { machine_id?: string | null; model?: string | null; code_key: string }) => `${l.machine_id ?? ""}|${l.model ? key(l.model) : ""}|${l.code_key}`;

function resolve(code: string, machine: string | null, lines: readonly MapLine[]): MapLine | null {
  const k = codeKey(code); const model = MACHINES.find((m) => m.id === machine)?.model;
  return lines.find((l) => l.code_key === k && l.machine_id && l.machine_id === machine) ?? lines.find((l) => l.code_key === k && l.model && model && key(l.model) === key(model)) ?? null;
}
const classify = (s: { machine: string; code: string }, nodes: readonly NodeIn[], lines: readonly MapLine[]): string => {
  const e = resolve(s.code, s.machine, lines); const leaf = e ? leafOf(e.reason_id, nodes) : null; return (leaf?.big_loss as string) ?? "unclassified";
};

function applyOps(ops: readonly MapOp[], current: readonly MapLine[], nodes: readonly NodeIn[]): MapLine[] {
  const map = new Map(current.map((l) => [scope(l), l]));
  const active = new Set(activeLeaves(nodes).map((r) => r.id));
  for (const o of ops) {
    if (!!o.machine_id === !!o.model) fail("A fault map line belongs to one machine or one machine model, not both and not neither.");
    const l = mapLine(o.code.trim(), o.reason_id ?? "", o.machine_id ?? null, o.model ?? null);
    if (!o.reason_id) { map.delete(scope(l)); continue; }
    if (!active.has(o.reason_id)) fail(`Fault code ${o.code} points at a reason that is not an active leaf of the loss tree.`);
    map.set(scope(l), l);
  }
  return [...map.values()];
}

function stateAfter(target: "tree" | "fault_map", proposed: Record<string, unknown>): { nodes: NodeIn[]; lines: MapLine[] } {
  const cur = db.nodes ?? [];
  if (target === "tree") {
    const nodes = validate((proposed.nodes as NodeIn[]) ?? [], cur);
    return { nodes, lines: db.map.map((l) => { const leaf = leafOf(l.reason_id, nodes); return leaf ? { ...l, reason_id: leaf.id } : l; }) };
  }
  return { nodes: cur, lines: applyOps((proposed.ops as MapOp[]) ?? [], db.map, cur) };
}

function previewOf(target: "tree" | "fault_map", proposed: Record<string, unknown>): Preview {
  const after = stateAfter(target, proposed); const old = db.nodes ?? [];
  const sum = (nodes: readonly NodeIn[], lines: readonly MapLine[]) => { const m: Record<string, number> = { unclassified: 0 }; BIG_LOSS_ORDER.forEach((k) => (m[k] = 0)); STOPS.forEach((s) => (m[classify(s, nodes, lines)] += s.minutes)); return m; };
  const b = sum(old, db.map); const a = sum(after.nodes, after.lines);
  const moved = STOPS.filter((s) => classify(s, old, db.map) !== classify(s, after.nodes, after.lines));
  const avail = (m: Record<string, number>) => BIG_LOSS_ORDER.filter((k) => FACTOR[k] === "availability").reduce((t, k) => t + m[k], 0);
  return {
    rows: [...BIG_LOSS_ORDER, "unclassified"].map((k) => ({ loss: k, label: BIG_LOSS_LABEL[k], before: b[k], after: a[k], change: a[k] - b[k] })),
    stops: STOPS.length, stops_moved: moved.length, minutes_moved: moved.reduce((t, s) => t + s.minutes, 0), availability_loss_before: avail(b), availability_loss_after: avail(a),
    excluded_before: b.planned_stop, excluded_after: a.planned_stop, days: 90, source: "Six big losses of Total Productive Maintenance; ISO 22400-2:2014.",
  };
}

function csvRows(text: string): { header: string[]; body: { n: number; cells: string[] }[] } {
  const delim = (text.match(/;/g)?.length ?? 0) > (text.match(/,/g)?.length ?? 0) ? ";" : ",";
  const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/).map((l, i) => ({ n: i + 1, cells: l.split(delim).map((c) => c.trim()) })).filter((r) => r.cells.some(Boolean));
  if (lines.length < 2) fail("The file needs a header row and at least one row.");
  return { header: lines[0].cells.map((h) => h.toLowerCase()), body: lines.slice(1) };
}
const bigOf = (t: string): string | null => { const k = t.trim().toLowerCase().replace(/[\s-]+/g, "_"); if ((BIG_LOSS_ORDER as readonly string[]).includes(k)) return k; const alias: Record<string, string> = { breakdown: "breakdowns", setup: "setup_changeover", changeover: "setup_changeover", minor_stop: "minor_stops", speed: "speed_loss", planned: "planned_stop", planned_stops: "planned_stop", startup_reject: "startup_rejects", production_reject: "production_rejects" }; return alias[k] ?? null; };

function treeFromCsv(text: string): [string[], string][] {
  const { header, body } = csvRows(text);
  const bi = header.findIndex((h) => ["big loss", "big_loss", "loss"].includes(h));
  if (bi < 0) fail("Add a “big loss” column: breakdowns, setup_changeover, minor_stops, speed_loss, startup_rejects, production_rejects or planned_stop.");
  const lv = [1, 2, 3].map((n) => header.indexOf(`level ${n}`)).filter((i) => i >= 0); const pi = header.indexOf("path");
  if (!lv.length && pi < 0) fail("Add “level 1”, “level 2”, “level 3” columns (or one “path” column).");
  const out: [string[], string][] = [];
  for (const r of body) {
    const names = lv.length ? lv.map((i) => r.cells[i]).filter(Boolean) : r.cells[pi].split(/\s*(?:>|›|\/)\s*/).filter(Boolean);
    if (!names.length) continue;
    const big = bigOf(r.cells[bi] ?? ""); if (!big) fail(`Row ${r.n}: “${r.cells[bi] ?? ""}” is not one of the six big losses (or planned stops).`);
    if (names.length > 3) fail(`Row ${r.n}: a reason has up to 3 levels.`);
    out.push([names, big!]);
  }
  if (!out.length) fail("No reasons found in the file.");
  return out;
}

const findByPath = (text: string, nodes: readonly NodeIn[]): NodeIn | null => {
  const want = text.split(/\s*(?:>|›|\/)\s*/).map(key).filter(Boolean); if (!want.length) return null;
  const leaves = activeLeaves(nodes);
  return leaves.find((l) => JSON.stringify(pathNames(l.id, nodes).map(key)) === JSON.stringify(want)) ?? (want.length === 1 ? (leaves.filter((l) => key(l.name) === want[0]).length === 1 ? leaves.find((l) => key(l.name) === want[0]) ?? null : null) : null);
};

function notLive(what: string) { if (db.live) fail(`This plant is live, so ${what} changes only through a change request that Production and Quality approve.`, 409); }
function store(nodes: NodeIn[], sample: boolean) { db.nodes = nodes; db.version += 1; db.sample = sample; db.map = db.map.map((l) => { const leaf = leafOf(l.reason_id, nodes); return leaf ? mapLine(l.code, leaf.id, l.machine_id ?? null, l.model_label ?? null, l.source ?? "manual") : l; }); }

const changeOut = (c: Change): Change => c;
function evalTeams(c: Change): void {
  const t = c.teams; c.waiting_for = t.filter((x) => x.state === "pending").map((x) => x.name);
  if (t.some((x) => x.state === "rejected")) c.status = "rejected"; else if (t.some((x) => x.state === "changes")) c.status = "changes_requested";
  else if (t.length && t.every((x) => x.state === "approved")) {
    c.status = "published"; c.published_at = new Date().toISOString();
    const after = stateAfter(c.target, c.proposed ?? {});
    if (c.target === "tree") store(after.nodes, false); else db.map = after.lines;
  }
}

export const mockLoss = {
  async overview(): Promise<Overview> { await pause(); return { tree: treeOut(), map_lines: db.map.length, my_team_ids: TEAMS.map((t) => t.id), is_admin: true, open_changes: db.changes.filter((c) => ["draft", "in_review", "changes_requested", "approved"].includes(c.status)).length }; },
  async reasons(): Promise<Reason[]> { await pause(); return treeOut().reasons; },
  async start(): Promise<Tree> { await pause(); if (db.nodes) fail("This plant already has a loss tree."); store(build(SAMPLE.map(([p, b]) => [p.split(" > "), b] as [string[], string])), true); return treeOut(); },
  async save(nodes: NodeIn[]): Promise<Tree> { await pause(); notLive("the loss tree"); store(validate(nodes, db.nodes), false); return treeOut(); },
  async importTree(csv: string): Promise<Tree> { await pause(); notLive("the loss tree"); store(validate(build(treeFromCsv(csv), db.nodes ?? []), db.nodes), false); return treeOut(); },
  async goLive(): Promise<Tree> { await pause(); if (!db.nodes) fail("Make the loss tree first."); db.live = true; return treeOut(); },
  async faultMap(): Promise<MapLine[]> { await pause(); return db.map; },
  async suggest(machineId: string, code: string): Promise<Suggest | null> { await pause(); const e = resolve(code, machineId, db.map); const leaf = e ? leafOf(e.reason_id, db.nodes ?? []) : null; return e && leaf ? { reason_id: leaf.id, label: pathNames(leaf.id, db.nodes ?? []).join(" › "), name: leaf.name, big_loss: leaf.big_loss as Suggest["big_loss"], fault_code: e.code, scope: e.machine_id ? "machine" : "model", source: "fault_map" } : null; },
  async unmapped(): Promise<Unmapped> {
    await pause(); const nodes = db.nodes ?? []; const agg = new Map<string, { code: string; machine: string; minutes: number; stops: number }>();
    for (const s of STOPS) { if (classify(s, nodes, db.map) !== "unclassified") continue; const k = `${s.machine}|${codeKey(s.code)}`; const a = agg.get(k) ?? { code: s.code, machine: s.machine, minutes: 0, stops: 0 }; a.minutes += s.minutes; a.stops += 1; agg.set(k, a); }
    const list = [...agg.values()].sort((a, b) => b.minutes - a.minutes); const total = list.reduce((t, a) => t + a.minutes, 0) || 1; let run = 0;
    return { plant_id: MOCK_PLANT, days: 90, minutes: total === 1 && !list.length ? 0 : total, items: list.map((a) => { run += a.minutes; const m = MACHINES.find((x) => x.id === a.machine)!; return { code: a.code, code_key: codeKey(a.code), machine_id: a.machine, machine_name: m.name, model: m.model, meaning: RECORD_CODES.find((r) => r.machine === a.machine && codeKey(r.code) === codeKey(a.code))?.meaning ?? null, minutes: a.minutes, stops: a.stops, cumulative_share: Math.min(1, run / total) }; }) };
  },
  async candidates(): Promise<Candidate[]> { await pause(); return RECORD_CODES.filter((r) => !resolve(r.code, r.machine, db.map)).map((r) => { const m = MACHINES.find((x) => x.id === r.machine)!; return { code: r.code, code_key: codeKey(r.code), meaning: r.meaning, usual_fix: r.usual_fix, machine_id: m.id, machine_name: m.name, model: m.model }; }); },
  async saveMap(ops: MapOp[]): Promise<{ lines: number; map: MapLine[] }> { await pause(); notLive("the fault-code map"); db.map = applyOps(ops, db.map, db.nodes ?? []); return { lines: db.map.length, map: db.map }; },
  async importMap(csv: string, apply: boolean): Promise<MapCsv> {
    await pause(); const { header, body } = csvRows(csv); const ci = header.findIndex((h) => ["code", "fault code"].includes(h)); const ri = header.findIndex((h) => ["reason", "path"].includes(h));
    if (ci < 0 || ri < 0) fail("The file needs a “code” column and a “reason” column (the reason's full path in the loss tree)."); const mi = header.indexOf("machine"); const di = header.indexOf("model");
    const lines: MapCsv["lines"] = []; const errors: MapCsv["errors"] = []; const nodes = db.nodes ?? [];
    for (const r of body) {
      const code = r.cells[ci] ?? ""; const leaf = findByPath(r.cells[ri] ?? "", nodes); const mname = mi >= 0 ? r.cells[mi] : ""; const machine = mname ? MACHINES.find((m) => key(m.name) === key(mname)) : null; const model = di >= 0 ? r.cells[di] : "";
      if (!leaf) { errors.push({ row: r.n, code, message: `Reason “${r.cells[ri] ?? ""}” is not a reason in the loss tree.` }); continue; }
      if (mname && !machine) { errors.push({ row: r.n, code, message: `Machine “${mname}” is not in this plant.` }); continue; }
      if (!machine && !model) { errors.push({ row: r.n, code, message: "A fault map line belongs to one machine or one machine model." }); continue; }
      lines.push({ code, reason_id: leaf.id, reason_label: pathNames(leaf.id, nodes).join(" › "), machine_id: machine?.id ?? null, model: machine ? null : model, row: r.n });
    }
    if (apply && lines.length) { notLive("the fault-code map"); db.map = applyOps(lines.map((l) => ({ code: l.code, reason_id: l.reason_id, machine_id: l.machine_id, model: l.model })), db.map, nodes); }
    return { lines, errors, saved: apply ? lines.length : 0 };
  },
  async preview(target: "tree" | "fault_map", proposed: Record<string, unknown>): Promise<Preview> { await pause(); return previewOf(target, proposed); },
  async propose(b: { target: "tree" | "fault_map"; proposed: Record<string, unknown>; title: string; reason: string; submit: boolean; your_name: string }): Promise<Change> {
    await pause(); const pv = previewOf(b.target, b.proposed); db.seq += 1;
    const c: Change = { id: `lc-${db.seq}`, plant_id: MOCK_PLANT, ref: `LT-${String(db.seq).padStart(4, "0")}`, target: b.target, title: b.title, reason: b.reason, status: "draft", round: 1, effective_on: null, requested_by: null, requested_by_name: b.your_name, submitted_at: null, decided_at: null, published_at: null, closed_reason: null, created_at: new Date().toISOString(), base_version: db.version, teams: [], waiting_for: [], preview: pv, proposed: b.proposed };
    db.changes.unshift(c); if (b.submit) return mockLoss.submit(c.id); return changeOut(c);
  },
  async submit(id: string): Promise<Change> {
    await pause(); const c = db.changes.find((x) => x.id === id) ?? fail("Not found", 404); if (!c.reason.trim()) fail("Say why the change is needed: the approving teams read it first.");
    c.status = "in_review"; c.submitted_at = new Date().toISOString(); c.preview = previewOf(c.target, c.proposed ?? {}); c.teams = TEAMS.map((t) => ({ team_id: t.id, name: t.name, state: "pending", by_name: null, comment: null, at: null })); c.waiting_for = TEAMS.map((t) => t.name); return changeOut(c);
  },
  async withdraw(id: string): Promise<Change> { await pause(); const c = db.changes.find((x) => x.id === id) ?? fail("Not found", 404); c.status = "withdrawn"; return changeOut(c); },
  async decide(id: string, teamId: string, decision: "approve" | "reject" | "changes", comment: string, name: string): Promise<Change> {
    await pause(); const c = db.changes.find((x) => x.id === id) ?? fail("Not found", 404); const t = c.teams.find((x) => x.team_id === teamId) ?? fail("That team does not approve this change.");
    if (c.status !== "in_review") fail("This request is not in review.", 409); if (decision !== "approve" && !comment.trim()) fail("Give the reason (reject) or say what to change (changes requested).");
    if (name === c.requested_by_name) fail("You asked for this change, so another person decides it.", 403);
    t.state = decision === "approve" ? "approved" : decision === "reject" ? "rejected" : "changes"; t.by_name = name; t.comment = comment || null; t.at = new Date().toISOString(); evalTeams(c); return changeOut(c);
  },
  async changes(): Promise<Change[]> { await pause(); return db.changes; },
};
