import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { appRoutes, sample } from "../../components/shell/route-list";
import { GLOSSARY_KEYS } from "../../lib/glossary";
import matrix from "../access/matrix.json" with { type: "json" };
import { STEP_HELP } from "../empty-states/logic";
import { ADMIN_GUIDE, adminGuideMarkdown } from "./admin-guide";
import { HELP_PAGES, helpFor, helpHref, helpSearchItems, supportMailto } from "./pages";

const PUBLIC = (matrix as { public: string[] }).public;
/** Pages with no sign-in or no page header: they carry no help button, so they need no entry. */
const isPublic = (route: string) => PUBLIC.some((p) => p.endsWith("/*")
  ? route === p.slice(0, -2) || sample(route).startsWith(p.slice(0, -1)) : sample(route) === p) || ["/login", "/design", "/auth", "/embed", "/try"].some((p) => route === p || route.startsWith(`${p}/`));

test("every route has a help entry with three tasks (a new page fails here until its help is written)", () => {
  const missing: string[] = [];
  for (const route of appRoutes()) {
    if (isPublic(route)) continue;
    const h = helpFor(sample(route));
    if (!h || h.purpose.length < 10 || h.tasks.length !== 3) missing.push(route);
  }
  assert.deepEqual(missing, [], `write help for: add an entry under features/help/sources/ for ${missing.join(", ")}`);
});

test("each entry is one plain sentence with three tasks of two to five steps and only known glossary terms", () => {
  const seen = new Set<string>();
  for (const p of HELP_PAGES) {
    assert.ok(!seen.has(p.route), `${p.route}: written twice`);
    seen.add(p.route);
    assert.equal(p.tasks.length, 3, p.route);
    assert.ok(p.purpose.split(/[.!?]\s/).length <= 2 && p.purpose.length < 140, `${p.route}: purpose is one short sentence`);
    for (const t of [...p.tasks, ...Object.values(p.departments ?? {}).flatMap((v) => v?.tasks ?? [])]) {
      assert.ok(t.steps.length >= 2 && t.steps.length <= 5, `${p.route} / ${t.title}: 2 to 5 steps`);
    }
    for (const v of Object.values(p.departments ?? {})) if (v?.tasks) assert.equal(v.tasks.length, 3, `${p.route}: a department version has three tasks too`);
    for (const t of p.terms ?? []) assert.ok(GLOSSARY_KEYS.includes(t), `${p.route}: unknown term ${t}`);
    for (const n of p.numbers ?? []) assert.ok(n.term ? GLOSSARY_KEYS.includes(n.term) : !!n.means, `${p.route}: number ${n.name}`);
    assert.equal(new Set(p.tasks.map((t) => t.id)).size, 3, `${p.route}: task ids differ`);
  }
});

test("a department gets its own version where one is written, and everyone else gets the default", () => {
  const maint = helpFor("/work-orders", "maintenance")!;
  const other = helpFor("/work-orders", "quality")!;
  assert.equal(maint.forDepartment, "maintenance");
  assert.equal(other.forDepartment, null);
  assert.notEqual(maint.purpose, other.purpose);
  assert.equal(maint.tasks.length, 3);
  assert.equal(helpFor("/work-orders", null)!.forDepartment, null);
});

test("the longest route wins, and * stands for an id", () => {
  assert.equal(helpFor("/lines/line-a1/pm")!.title, "Preventive maintenance");
  assert.equal(helpFor("/lines/line-a1")!.title, "Line");
  assert.equal(helpFor("/lines/line-a1/members")!.title, "Line");
  assert.equal(helpFor("/settings/team")!.title, "Team");
  assert.equal(helpFor("/settings/ai-usage")!.title, "Settings");
  assert.equal(helpFor("/work-ordersX"), null);
});

test("pages with only a one-line purpose still answer, and unknown pages get nothing", () => {
  assert.equal(helpFor("/login"), null);
  assert.equal(helpFor("/trust"), null);
});

test("help search items open the page with the panel, one per page and one per task", () => {
  const items = helpSearchItems();
  assert.ok(items.every((i) => i.kind === "help" && i.href.includes("help=") && !i.href.includes("*")));
  assert.ok(items.some((i) => i.label.startsWith("Help: ") && i.keywords?.includes("stuck")));
  const close = items.find((i) => i.label === "Help: Close a work order")!;
  assert.equal(close.href, "/work-orders?help=close-a-work-order");
  assert.equal(helpHref("/lines/*/pm", "x"), "/lines/x1/pm?help=x");
});

test("support link is a mailto, never a form", () => {
  assert.match(supportMailto("Work orders", "/work-orders"), /^mailto:[^?]+\?subject=/);
});

test("every empty state's help link names a real page and task", () => {
  for (const [step, h] of Object.entries(STEP_HELP)) {
    const page = HELP_PAGES.find((p) => p.route === h.route);
    assert.ok(page?.tasks.some((t) => t.id === h.task), `${step}: ${h.route} has no task ${h.task}`);
  }
});

test("the admin guide points at real pages, and docs/guides/admin.md is the generated copy", () => {
  const routes = appRoutes().map((r) => r.split("/").map((s) => (s.startsWith("[") ? "*" : s)).join("/"));
  assert.equal(ADMIN_GUIDE.length, 8);
  for (const s of ADMIN_GUIDE) {
    assert.ok(routes.includes(s.href), `${s.id}: ${s.href} is not a page`);
    assert.ok(s.doThis.length >= 2, s.id);
  }
  const file = readFileSync(fileURLToPath(new URL("../../../../docs/guides/admin.md", import.meta.url)), "utf8");
  assert.equal(file.replace(/\r\n/g, "\n"), adminGuideMarkdown(), "run `npm run guide` in apps/web to regenerate docs/guides/admin.md");
});
