/** Offline stand-in for the Line Hub API (no API configured). Four sample people on the demo lines; "view as" lets
 *  one browser play each of them. It mirrors the server's rules (rules.review_routing) only so the screens can be
 *  seen; on the real app the server decides who may approve. */
import { isAway, lineDiff, safetyWords, stewardWarnings } from "./logic";
import type {
  Activity, AnswerSource, ChangeRequest, CrItem, Decision, Handover, Hub, MainItem, OwnedList, Person, Project,
  Routing, Steward, StewardIn, Stewards, WorkItem, WorkItemIn,
} from "./types";

export const PEOPLE: Person[] = [
  { user_id: "u-olga", name: "Olga Novak", role: "Line owner" },
  { user_id: "u-ben", name: "Ben Okafor", role: "Backup" },
  { user_id: "u-erin", name: "Erin Walsh", role: "Controls engineer" },
  { user_id: "u-tom", name: "Tom Reyes", role: "Maintenance" },
];
const ADMIN = "u-olga";
const name = (id: string) => PEOPLE.find((p) => p.user_id === id)?.name ?? "Someone";

let viewer = "u-erin";
export const mockViewer = () => { get(); return viewer; };
const viewerListeners = new Set<() => void>();
export function subscribeViewer(fn: () => void): () => void {
  viewerListeners.add(fn);
  return () => { viewerListeners.delete(fn); };
}
export function setMockViewer(id: string) {
  viewer = id;
  viewerListeners.forEach((fn) => fn());
  try { sessionStorage.setItem("racklore.hub.viewer", id); } catch { /* no storage */ }
}
function loadViewer() {
  try { viewer = sessionStorage.getItem("racklore.hub.viewer") ?? viewer; } catch { /* no storage */ }
}

const iso = (d: Date) => d.toISOString().slice(0, 10);
const day = (offset: number) => iso(new Date(Date.now() + offset * 86_400_000));
export const mockToday = () => day(0);
let seq = 0;
const nid = (p: string) => `${p}-${Date.now().toString(36)}-${(seq++).toString(36)}`;
const now = () => new Date().toISOString();

interface Db {
  stewards: Record<string, StewardIn[]>;
  main: MainItem[];
  items: WorkItem[];
  projects: Project[];
  crs: ChangeRequest[];
  handovers: Handover[];
}

const GUIDE = "Filler stops on low air pressure (E04)\n1. Check the main air gauge at the filler: it must read 5.5 bar or more.\n2. Drain the water trap on the drop to the filler.\n3. If the pressure is still low, check the regulator on the valve bank.\n4. Reset E04 on the HMI and run 20 bottles.";
const CHANGEOVER = "Changeover 500 ml to 1 l\n1. Run the filler empty.\n2. Swap the starwheels (blue set for 1 l).\n3. Set the fill height to 212 mm on recipe 4.\n4. First 10 bottles: check the fill weight.";

function mainItem(p: Partial<MainItem> & Pick<MainItem, "id" | "title" | "kind" | "body">): MainItem {
  return {
    line_id: "line-a1", machine_id: null, machine_name: null, tags: [], file_ref: null, filename: null,
    revision_id: nid("rev"), label: "A", approver_name: "Olga Novak", change_note: "First release",
    released_at: `${day(-20)}T14:05:00Z`, history: [], trust: "Line main: every change has a named approver and a reason",
    ...p,
  };
}

function seed(): Db {
  const guide = mainItem({ id: "main-air", title: "Filler stops on low air pressure", kind: "troubleshooting", body: GUIDE,
    machine_id: "m-a1-filler", machine_name: "Filler PLC cell", label: "B", approver_name: "Ben Okafor",
    change_note: "Added the water trap step after the 2 a.m. stop", released_at: `${day(-2)}T09:12:00Z` });
  guide.history = [
    { revision_id: guide.revision_id, label: "B", approver_name: "Ben Okafor", change_note: guide.change_note, released_at: guide.released_at, status: "released" },
    { revision_id: "rev-air-a", label: "A", approver_name: "Olga Novak", change_note: "First release", released_at: `${day(-40)}T10:00:00Z`, status: "superseded" },
  ];
  const sop = mainItem({ id: "main-changeover", title: "Changeover 500 ml to 1 l", kind: "sop", body: CHANGEOVER });
  sop.history = [{ revision_id: sop.revision_id, label: "A", approver_name: "Olga Novak", change_note: "First release", released_at: sop.released_at, status: "released" }];
  const contacts = mainItem({ id: "main-contacts", title: "Who to call", kind: "contacts",
    body: "Filler OEM hotline: +1 555 0100 (24 h)\nAir compressor service: +1 555 0144\nShift lead nights: radio channel 3" });
  contacts.history = [{ revision_id: contacts.revision_id, label: "A", approver_name: "Olga Novak", change_note: "First release", released_at: contacts.released_at, status: "released" }];
  const merged: ChangeRequest = {
    id: "cr-air-b", line_id: "line-a1", author_id: "u-tom", author_name: "Tom Reyes", title: "Suggested edit: Filler stops on low air pressure",
    reason: "Added the water trap step after the 2 a.m. stop", target: "line_main", source: "floor_suggestion", status: "merged",
    safety: false, safety_matched: [], diff_summary: { items: 1, new: 0, added: 1, removed: 0 }, approver_name: "Ben Okafor",
    covering_for: "Olga Novak", merged_at: `${day(-2)}T09:12:00Z`, closed_reason: null, created_at: `${day(-3)}T02:20:00Z`,
    updated_at: `${day(-2)}T09:12:00Z`, items: [], reviews: [], routing: null, can_approve: false, mine: false,
  };
  const draft: WorkItem = {
    id: "w-valve14", owner_id: "u-erin", mine: true, line_id: "line-a1", machine_id: "m-a1-filler", project_id: null,
    kind: "troubleshooting", title: "Fill valve 14 drips after CIP",
    body: "Fill valve 14 drips after CIP\n1. Check the valve seat for product build-up.\n2. Replace the O-ring (kit in bin B-07).\n3. Run 20 bottles and watch station 14.",
    file_ref: null, filename: null, tags: [], visibility: "private", shared_with: [], status: "draft", library_item_id: null,
    source: "workspace", open_change_request_id: null, created_at: `${day(-1)}T16:00:00Z`, updated_at: `${day(-1)}T16:00:00Z`, label: "draft",
  };
  const retrofit: WorkItem = {
    ...draft, id: "w-retrofit", title: "Servo sizing for the 2027 retrofit", kind: "note", machine_id: null,
    body: "Capper servo: check torque margin at 1 l bottles. Ask Ben about the spare drive.", project_id: "p-retrofit",
    visibility: "shared", shared_with: ["u-ben"],
  };
  return {
    stewards: {
      "line-a1": [
        { user_id: "u-olga", role: "owner", display_name: "Olga Novak", safety_reviewer: true, away_from: day(-1), away_until: day(11) },
        { user_id: "u-ben", role: "backup", display_name: "Ben Okafor", safety_reviewer: false, away_from: null, away_until: null },
      ],
      "line-a2": [{ user_id: "u-olga", role: "owner", display_name: "Olga Novak", safety_reviewer: true, away_from: null, away_until: null }],
    },
    main: [guide, sop, contacts],
    items: [draft, retrofit],
    projects: [{ id: "p-retrofit", owner_id: "u-erin", line_id: "line-a1", title: "2027 filler retrofit", horizon: "long",
      visibility: "private", shared_with: [], item_count: 1, created_at: `${day(-30)}T10:00:00Z` }],
    crs: [merged],
    handovers: [],
  };
}

const DB_KEY = "racklore.hub.mock.v1";
let db: Db | null = null;
/** The sample data survives a page reload in this tab (sessionStorage), like the "view as" choice. */
function get(): Db {
  if (!db) {
    loadViewer();
    try { const raw = sessionStorage.getItem(DB_KEY); db = raw ? (JSON.parse(raw) as Db) : null; } catch { db = null; }
    db = db ?? seed();
  }
  return db;
}
function save() {
  try { sessionStorage.setItem(DB_KEY, JSON.stringify(db)); } catch { /* no storage */ }
}
export function resetLineHubMock() {
  db = null; viewer = "u-erin";
  try { sessionStorage.removeItem(DB_KEY); sessionStorage.removeItem("racklore.hub.viewer"); } catch { /* no storage */ }
}

function notFound(what: string): never {
  throw Object.assign(new Error(`${what} not found`), { status: 404 });
}
function forbidden(msg: string): never {
  throw Object.assign(new Error(msg), { status: 403 });
}

// ---- stewards and routing (mirror of rules.review_routing) ----------------------------------------------------

const RANK = { owner: 0, backup: 1, reviewer: 2 } as const;
const ordered = (l: StewardIn[]) => [...l].sort((a, b) => RANK[a.role] - RANK[b.role] || a.display_name.localeCompare(b.display_name));

function toSteward(s: StewardIn): Steward { return { ...s, away_today: isAway(s, mockToday()) }; }

export function mockStewards(lineId: string): Stewards {
  const list = ordered(get().stewards[lineId] ?? []);
  const today = mockToday();
  const owner = list.find((s) => s.role === "owner");
  const cover = owner && isAway(owner, today) ? list.find((s) => s.role === "backup" && !isAway(s, today)) : undefined;
  const ask = owner && !isAway(owner, today) ? owner : list.find((s) => s.role !== "owner" && !isAway(s, today));
  return { line_id: lineId, stewards: list.map(toSteward), warnings: stewardWarnings(list),
    covering: cover ? toSteward(cover) : null, ask: ask ? toSteward(ask) : null,
    source: "Review routing review-routing-1.0.0 (packages/rules/src/rules/review_routing.py)" };
}

function route(lineId: string, authorId: string | null, safety: boolean): Routing {
  const list = ordered(get().stewards[lineId] ?? []);
  const today = mockToday();
  const owner = list.find((s) => s.role === "owner");
  const ownerAway = !!owner && isAway(owner, today);
  const cover = ownerAway ? list.find((s) => s.role === "backup" && !isAway(s, today)) : undefined;
  const present = list.filter((s) => !isAway(s, today) && s.user_id !== authorId);
  const approvers = safety ? present.filter((s) => s.role === "owner" || s.safety_reviewer) : present;
  const reasons: string[] = [];
  if (ownerAway && owner) reasons.push(`Owner ${owner.display_name} is away until ${owner.away_until}. ${cover ? `Backup covers: ${cover.display_name}.` : "No backup is available."}`);
  if (safety) reasons.push(approvers.length ? "Touches safety: needs the line owner or a safety reviewer." : "Touches safety: waits for the line owner or a safety reviewer; nobody qualified is available.");
  else if (!approvers.length) reasons.push("Nobody on the steward list can review today: add a backup or a reviewer.");
  const covering = cover && approvers.some((a) => a.user_id === cover.user_id) ? cover : undefined;
  return { state: approvers.length ? "routed" : "unrouted", primary: approvers[0]?.user_id ?? null,
    primary_name: approvers[0]?.display_name ?? null, covering: covering?.user_id ?? null, covering_name: covering?.display_name ?? null,
    approvers: approvers.map((a) => a.user_id), safety, rule: safety ? "REVIEW-SAFETY-1" : "REVIEW-ROUTE-1", reasons,
    warnings: stewardWarnings(list), source: "Review routing review-routing-1.0.0 (packages/rules/src/rules/review_routing.py)" };
}

export function mockSetStewards(lineId: string, list: StewardIn[]): Stewards {
  const cur = get().stewards[lineId] ?? [];
  const owner = cur.find((s) => s.role === "owner");
  if (owner && owner.user_id !== viewer && viewer !== ADMIN) forbidden("Only the line owner or an admin changes the stewards");
  get().stewards[lineId] = list.map((s) => ({ ...s }));
  save();
  return mockStewards(lineId);
}

export function mockSetAway(lineId: string, userId: string, from: string | null, until: string | null): Stewards {
  const s = (get().stewards[lineId] ?? []).find((x) => x.user_id === userId) ?? notFound("Steward");
  s.away_from = from; s.away_until = until;
  save();
  return mockStewards(lineId);
}

// ---- line main ---------------------------------------------------------------------------------------------

function activity(lineId: string): Activity[] {
  return get().crs.filter((c) => c.line_id === lineId && c.status === "merged")
    .sort((a, b) => (b.merged_at ?? "").localeCompare(a.merged_at ?? ""))
    .map((c) => ({ change_request_id: c.id, title: c.title, reason: c.reason, author_name: c.author_name,
      approver_name: c.approver_name, covering_for: c.covering_for, source: c.source, items: Math.max(1, c.items.length),
      item_titles: c.items.length ? c.items.map((i) => i.title) : [c.title.replace(/^Suggested edit: /, "")], merged_at: c.merged_at ?? "" }));
}

export function mockHub(lineId: string): Hub {
  const st = mockStewards(lineId);
  const open = get().crs.filter((c) => c.line_id === lineId && ["open", "changes_requested", "approved"].includes(c.status));
  const owner = st.stewards.find((s) => s.role === "owner");
  const note = owner?.away_today
    ? `${owner.display_name} is away until ${owner.away_until}. ${st.covering ? `${st.covering.display_name} is covering reviews and questions.` : "No backup is available: add one."}`
    : null;
  return { line_id: lineId, stewards: st, main_count: get().main.filter((m) => m.line_id === lineId).length, main_more: false,
    open_change_requests: open.length, waiting_on_me: open.filter((c) => c.status === "open" && withView(c).can_approve).length,
    activity: activity(lineId), covering_note: note };
}

export function mockMain(lineId: string, q?: string, kind?: string): MainItem[] {
  const t = (q ?? "").trim().toLowerCase();
  return get().main.filter((m) => m.line_id === lineId && (!kind || m.kind === kind)
    && (!t || m.title.toLowerCase().includes(t) || (m.body ?? "").toLowerCase().includes(t)));
}

export function mockMainItem(id: string): MainItem {
  return get().main.find((m) => m.id === id) ?? notFound("Line main item");
}

export function mockAnswerSources(lineId: string, q: string): AnswerSource[] {
  const t = q.trim().toLowerCase();
  const hit = (s: string | null) => !t || (s ?? "").toLowerCase().includes(t);
  const main: AnswerSource[] = mockMain(lineId).filter((m) => hit(m.title) || hit(m.body)).map((m) => ({ label: "line main",
    title: m.title, text: m.body, kind: m.kind, library_item_id: m.id, revision_label: m.label, workspace_item_id: null }));
  const drafts: AnswerSource[] = get().items.filter((w) => w.owner_id === viewer && w.line_id === lineId && w.status !== "published"
    && (hit(w.title) || hit(w.body))).map((w) => ({ label: "draft", title: w.title, text: w.body, kind: w.kind,
      library_item_id: null, revision_label: null, workspace_item_id: w.id }));
  return [...main, ...drafts];
}

// ---- workspace ----------------------------------------------------------------------------------------------

const visible = (w: WorkItem) => w.owner_id === viewer || (w.visibility === "shared" && w.shared_with.includes(viewer));
const view = (w: WorkItem): WorkItem => ({ ...w, mine: w.owner_id === viewer });

export function mockItems(opts: { mineOnly?: boolean; lineId?: string } = {}): WorkItem[] {
  return get().items.filter((w) => visible(w) && (!opts.mineOnly || w.owner_id === viewer) && (!opts.lineId || w.line_id === opts.lineId)).map(view);
}

export function mockItem(id: string): WorkItem {
  const w = get().items.find((x) => x.id === id);
  if (!w || !visible(w)) notFound("Draft");
  return view(w);
}

export function mockCreateItem(p: WorkItemIn): WorkItem {
  if (!p.title.trim() || !p.body.trim()) throw Object.assign(new Error("A title and some text are needed"), { status: 422 });
  const w: WorkItem = { id: nid("w"), owner_id: viewer, mine: true, line_id: p.line_id, machine_id: p.machine_id ?? null,
    project_id: p.project_id ?? null, kind: p.kind, title: p.title.trim(), body: p.body, file_ref: null, filename: null, tags: [],
    visibility: p.visibility, shared_with: p.visibility === "shared" ? p.shared_with : [], status: "draft", library_item_id: null,
    source: "workspace", open_change_request_id: null, created_at: now(), updated_at: now(), label: "draft" };
  get().items.push(w);
  save();
  return view(w);
}

function own(id: string): WorkItem {
  const w = get().items.find((x) => x.id === id);
  if (!w || w.owner_id !== viewer) notFound("Draft");
  return w;
}

export function mockUpdateItem(id: string, patch: { title?: string; body?: string }): WorkItem {
  const w = own(id);
  if (patch.title != null) w.title = patch.title;
  if (patch.body != null) w.body = patch.body;
  if (w.status === "published") w.status = "draft";
  w.updated_at = now();
  save();
  return view(w);
}

export function mockShare(id: string, visibility: "private" | "shared", sharedWith: string[]): WorkItem {
  const w = own(id);
  const people = sharedWith.filter((u) => u !== viewer);
  if (visibility === "shared" && !people.length) throw Object.assign(new Error("Name at least one person to share with"), { status: 422 });
  w.visibility = visibility; w.shared_with = visibility === "shared" ? people : [];
  save();
  return view(w);
}

export function mockProjects(): Project[] {
  return get().projects.filter((p) => p.owner_id === viewer).map((p) => ({ ...p, item_count: get().items.filter((w) => w.project_id === p.id).length }));
}

export function mockBranch(mainId: string): WorkItem {
  const m = mockMainItem(mainId);
  const w = mockCreateItem({ kind: m.kind, title: m.title, body: m.body ?? "", line_id: m.line_id, machine_id: m.machine_id, visibility: "private", shared_with: [] });
  own(w.id).library_item_id = m.id;
  save();
  return mockItem(w.id);
}

// ---- change requests ----------------------------------------------------------------------------------------

function withView(c: ChangeRequest): ChangeRequest {
  const open = ["open", "changes_requested", "approved"].includes(c.status);
  const routing = open ? route(c.line_id, c.author_id, c.safety) : null;
  return { ...c, routing, can_approve: !!routing && c.status === "open" && routing.state === "routed" && routing.approvers.includes(viewer),
    mine: c.author_id === viewer };
}

export function mockChangeRequests(lineId: string): ChangeRequest[] {
  return get().crs.filter((c) => c.line_id === lineId).sort((a, b) => b.created_at.localeCompare(a.created_at)).map(withView);
}

export function mockChangeRequest(id: string): ChangeRequest {
  return withView(get().crs.find((c) => c.id === id) ?? notFound("Change request"));
}

export function mockReviewQueue(): ChangeRequest[] {
  return get().crs.filter((c) => c.status === "open").map(withView).filter((c) => c.can_approve);
}

function crItem(w: Pick<WorkItem, "kind" | "title" | "body" | "machine_id"> & { id: string | null; library_item_id: string | null }): CrItem {
  const before = w.library_item_id ? get().main.find((m) => m.id === w.library_item_id)?.body ?? null : null;
  return { id: nid("ci"), workspace_item_id: w.id, library_item_id: w.library_item_id, machine_id: w.machine_id, kind: w.kind,
    title: w.title, body: w.body, filename: null, before_body: before, diff: lineDiff(before, w.body), revision_id: null,
    is_new: !w.library_item_id };
}

function summary(items: CrItem[]): ChangeRequest["diff_summary"] {
  return { items: items.length, new: items.filter((i) => i.is_new).length,
    added: items.reduce((n, i) => n + i.diff.filter((d) => d.op === "+").length, 0),
    removed: items.reduce((n, i) => n + i.diff.filter((d) => d.op === "-").length, 0) };
}

export function mockOpenCr(lineId: string, itemIds: string[], title: string, reason: string, yourName: string): ChangeRequest {
  if (!itemIds.length) throw Object.assign(new Error("Pick at least one item to publish"), { status: 422 });
  const ws = itemIds.map(own);
  const items = ws.map((w) => crItem(w));
  const words = ws.flatMap((w) => safetyWords(w.kind, w.title, w.body ?? ""));
  const c: ChangeRequest = { id: nid("cr"), line_id: lineId, author_id: viewer, author_name: yourName || name(viewer), title, reason,
    target: "line_main", source: "workspace", status: "open", safety: words.length > 0, safety_matched: [...new Set(words)],
    diff_summary: summary(items), approver_name: null, covering_for: null, merged_at: null, closed_reason: null,
    created_at: now(), updated_at: now(), items, reviews: [], routing: null, can_approve: false, mine: true };
  get().crs.push(c);
  for (const w of ws) { w.status = "in_review"; w.line_id = w.line_id ?? lineId; w.open_change_request_id = c.id; }
  save();
  return withView(c);
}

export function mockSuggest(mainId: string, body: string, reason: string, yourName: string): ChangeRequest {
  const m = mockMainItem(mainId);
  const item = crItem({ id: null, library_item_id: m.id, kind: m.kind, title: m.title, body, machine_id: m.machine_id });
  const words = safetyWords(m.kind, m.title, body);
  const c: ChangeRequest = { id: nid("cr"), line_id: m.line_id, author_id: viewer, author_name: yourName || name(viewer),
    title: `Suggested edit: ${m.title}`, reason, target: "line_main", source: "floor_suggestion", status: "open",
    safety: words.length > 0, safety_matched: words, diff_summary: summary([item]), approver_name: null, covering_for: null,
    merged_at: null, closed_reason: null, created_at: now(), updated_at: now(), items: [item], reviews: [], routing: null,
    can_approve: false, mine: true };
  get().crs.push(c);
  save();
  return withView(c);
}

function setItems(c: ChangeRequest, status: WorkItem["status"]) {
  for (const i of c.items) {
    const w = get().items.find((x) => x.id === i.workspace_item_id);
    if (w && w.status !== "published") { w.status = status; if (status === "draft") w.open_change_request_id = null; }
  }
}

export function mockReview(id: string, decision: Decision, comment: string | null): ChangeRequest {
  const c = get().crs.find((x) => x.id === id) ?? notFound("Change request");
  const v = withView(c);
  const me = (get().stewards[c.line_id] ?? []).find((s) => s.user_id === viewer);
  const who = me?.display_name ?? name(viewer);
  if (decision !== "comment" && !v.can_approve) forbidden(`You can't ${decision.replace("_", " ")} this change. ${v.routing?.reasons.join(" ") || "A steward of this line reviews it."}`);
  if (decision === "request_changes" && !comment?.trim()) throw Object.assign(new Error("Say what to change"), { status: 422 });
  const cover = v.routing?.covering === viewer ? (get().stewards[c.line_id] ?? []).find((s) => s.role === "owner")?.display_name ?? null : null;
  c.reviews.push({ id: nid("rv"), reviewer_id: viewer, reviewer_name: who, decision, comment: comment?.trim() || null, covering_for: cover, created_at: now() });
  if (decision === "request_changes") { c.status = "changes_requested"; setItems(c, "draft"); }
  if (decision === "approve") {
    c.approver_name = who; c.covering_for = cover; c.status = "merged"; c.merged_at = now();
    for (const it of c.items) {
      let m = it.library_item_id ? get().main.find((x) => x.id === it.library_item_id) : undefined;
      const label = m ? String.fromCharCode(m.label.charCodeAt(0) + 1) : "A";
      const rev = { revision_id: nid("rev"), label, approver_name: who, change_note: c.reason, released_at: now(), status: "released" };
      if (!m) {
        m = mainItem({ id: nid("main"), line_id: c.line_id, title: it.title, kind: it.kind, body: it.body, machine_id: it.machine_id, history: [] });
        get().main.push(m);
      }
      m.history = [rev, ...m.history.map((h) => ({ ...h, status: "superseded" }))];
      Object.assign(m, { body: it.body, title: it.title, label, revision_id: rev.revision_id, approver_name: who, change_note: c.reason, released_at: rev.released_at });
      it.library_item_id = m.id; it.revision_id = rev.revision_id;
      const w = get().items.find((x) => x.id === it.workspace_item_id);
      if (w) { w.status = "published"; w.library_item_id = m.id; w.open_change_request_id = null; }
    }
  }
  c.updated_at = now();
  save();
  return withView(c);
}

export function mockClose(id: string, reason: string): ChangeRequest {
  const c = get().crs.find((x) => x.id === id) ?? notFound("Change request");
  c.status = "closed"; c.closed_reason = reason; setItems(c, "draft");
  save();
  return withView(c);
}

// ---- handover --------------------------------------------------------------------------------------------------

export function mockOwned(userId: string): OwnedList {
  if (viewer !== ADMIN) forbidden("Only owners and admins hand over another person's line work");
  const d = get();
  const items = [
    ...d.items.filter((w) => w.owner_id === userId).map((w) => ({ kind: "workspace_item" as const, id: w.id, title: w.title, line_id: w.line_id, detail: w.status })),
    ...d.projects.filter((p) => p.owner_id === userId).map((p) => ({ kind: "workspace_project" as const, id: p.id, title: p.title, line_id: p.line_id, detail: p.horizon })),
    ...d.crs.filter((c) => c.author_id === userId && ["open", "changes_requested", "approved"].includes(c.status)).map((c) => ({ kind: "change_request" as const, id: c.id, title: c.title, line_id: c.line_id, detail: c.status })),
    ...Object.entries(d.stewards).flatMap(([line, l]) => l.filter((s) => s.user_id === userId).map((s) => ({ kind: "stewardship" as const, id: `${line}:${s.user_id}`, title: s.role, line_id: line, detail: s.display_name }))),
  ];
  const skipped = d.handovers.some((h) => h.from_user === userId && h.skipped);
  return { user_id: userId, items, handover_required: !skipped && items.length > 0 };
}

export function mockHandover(from: string, to: string, toName: string): Handover {
  if (viewer !== ADMIN) forbidden("Only owners and admins hand over another person's line work");
  const d = get();
  const moved: Record<string, string[]> = { workspace_items: [], workspace_projects: [], change_requests: [], stewardships: [] };
  for (const w of d.items.filter((x) => x.owner_id === from)) { w.owner_id = to; w.shared_with = w.shared_with.filter((u) => u !== to); if (!w.shared_with.length) w.visibility = "private"; moved.workspace_items.push(w.id); }
  for (const p of d.projects.filter((x) => x.owner_id === from)) { p.owner_id = to; moved.workspace_projects.push(p.id); }
  for (const c of d.crs.filter((x) => x.author_id === from && ["open", "changes_requested", "approved"].includes(x.status))) { c.author_id = to; c.author_name = toName; moved.change_requests.push(c.id); }
  for (const [line, list] of Object.entries(d.stewards)) {
    const mine = list.find((s) => s.user_id === from);
    if (!mine) continue;
    const theirs = list.find((s) => s.user_id === to);
    if (theirs) { d.stewards[line] = list.filter((s) => s !== mine); if (mine.role === "owner") theirs.role = "owner"; }
    else Object.assign(mine, { user_id: to, display_name: toName, away_from: null, away_until: null });
    moved.stewardships.push(`${line}:${from}`);
  }
  const h: Handover = { id: nid("ho"), from_user: from, to_user: to, to_name: toName, line_id: null, skipped: false, reason: null, items_moved: moved, at: now() };
  d.handovers.push(h);
  save();
  return h;
}

export function mockSkipHandover(from: string, reason: string): Handover {
  if (viewer !== ADMIN) forbidden("Only owners and admins hand over another person's line work");
  if (!reason.trim()) throw Object.assign(new Error("A reason is required to skip"), { status: 422 });
  const h: Handover = { id: nid("ho"), from_user: from, to_user: null, to_name: null, line_id: null, skipped: true, reason, items_moved: {}, at: now() };
  get().handovers.push(h);
  save();
  return h;
}
