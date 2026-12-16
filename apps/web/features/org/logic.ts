/** Display rules of the org chart (brief 223). Pure; unit-tested. The server decides who sees what and re-checks every
 *  write; the health and CSV rules here run the offline demo and mirror rules/org.py. */
import type { Department, Health, ImportPreview, ImportRow, Named, PositionView, Targets } from "./types";

export const LEVELS = ["director", "manager", "lead", "individual"] as const;
export const LEVEL_LABEL: Record<string, string> = { director: "Director", manager: "Manager", lead: "Lead", individual: "Individual" };
export const MAX_DIRECT_REPORTS = 25;
export const MAX_ROWS = 2000;
export const REQUIRED_COLUMNS = ["email", "title", "department", "plant", "manager_email"];
export const CSV_TEMPLATE = `${REQUIRED_COLUMNS.join(",")},dotted_line\n`;

export const personName = (p: Pick<PositionView, "user_id" | "name" | "email">): string =>
  p.user_id ? p.name ?? p.email ?? "A member with no name" : "Vacant";

export type Node = { position: PositionView; children: Node[] };

export function buildTree(positions: PositionView[]): Node[] {
  const nodes = new Map(positions.map((p) => [p.id, { position: p, children: [] as Node[] }]));
  const roots: Node[] = [];
  for (const n of nodes.values()) {
    const parent = n.position.reports_to_position_id ? nodes.get(n.position.reports_to_position_id) : undefined;
    (parent ? parent.children : roots).push(n);
  }
  const order = (a: Node, b: Node) => b.children.length - a.children.length || a.position.title.localeCompare(b.position.title);
  for (const n of nodes.values()) n.children.sort(order);
  return roots.sort(order);
}

/** False when the move would put someone under their own subtree. */
export function canMove(positions: PositionView[], id: string, newParent: string | null): boolean {
  const parents = new Map(positions.map((p) => [p.id, p.reports_to_position_id]));
  const seen = new Set<string>();
  for (let node = newParent; node && !seen.has(node); node = parents.get(node) ?? null) {
    if (node === id) return false;
    seen.add(node);
  }
  return true;
}

/** Position id -> people directly under it. Vacant seats are looked through. */
export function directReports(positions: PositionView[]): Map<string, number> {
  const byId = new Map(positions.map((p) => [p.id, p]));
  const out = new Map<string, number>();
  for (const p of positions) {
    if (!p.user_id) continue;
    const seen = new Set([p.id]);
    let up = p.reports_to_position_id ? byId.get(p.reports_to_position_id) : undefined;
    while (up && !up.user_id && !seen.has(up.id)) {
      seen.add(up.id);
      up = up.reports_to_position_id ? byId.get(up.reports_to_position_id) : undefined;
    }
    if (up) out.set(up.id, (out.get(up.id) ?? 0) + 1);
  }
  return out;
}

export function health(positions: PositionView[], lines: Named[], machines: (Named & { line_id: string })[]): Health {
  const owned = new Set(positions.filter((p) => p.user_id).flatMap((p) => p.owns.map((o) => `${o.kind}:${o.target_id}`)));
  const reports = directReports(positions);
  return {
    people_without_department: positions.filter((p) => p.user_id && !p.department_id)
      .map((p) => ({ user_id: p.user_id as string, name: personName(p), title: p.title })),
    lines_without_owner: lines.filter((l) => !owned.has(`line:${l.id}`)),
    machines_without_owner: machines.filter((m) => !owned.has(`machine:${m.id}`) && !owned.has(`line:${m.line_id}`)),
    wide_spans: positions.filter((p) => p.user_id && (reports.get(p.id) ?? 0) > MAX_DIRECT_REPORTS)
      .map((p) => ({ user_id: p.user_id as string, name: personName(p), direct_reports: reports.get(p.id) as number })),
    vacant_positions: positions.filter((p) => !p.user_id).map((p) => ({ position_id: p.id, title: p.title })),
    max_direct_reports: MAX_DIRECT_REPORTS,
  };
}

export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [], cell = "", quoted = false;
  const src = text.replace(/^﻿/, "");
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (quoted) {
      if (c === '"' && src[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') quoted = false; else cell += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && src[i + 1] === "\n") i++;
      row.push(cell); rows.push(row); row = []; cell = "";
    } else cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  return rows;
}

export type CsvContext = {
  departments: Department[]; plants: Targets["plants"]; lines: Targets["lines"]; projects: Targets["projects"]; positions: PositionView[];
};

export function validateCsv(text: string, ctx: CsvContext): ImportPreview {
  const fail = (m: string): ImportPreview => ({ ok: false, error_count: 1, file_errors: [m], rows: [] });
  const [head, ...body] = parseCsv(text);
  const header = (head ?? []).map((h) => h.trim().toLowerCase());
  const missing = REQUIRED_COLUMNS.filter((c) => !header.includes(c));
  if (missing.length) return fail(`Missing column(s): ${missing.join(", ")}`);
  const data = body.map((cells, i) => ({ cells, line: i + 2 })).filter((r) => r.cells.some((c) => c.trim()));
  if (!data.length) return fail("The file has no rows");
  if (data.length > MAX_ROWS) return fail(`At most ${MAX_ROWS} rows in one file`);

  const lower = (s: string) => s.toLowerCase();
  const depts = new Map(ctx.departments.flatMap((d) => [[lower(d.key), d.key], [lower(d.name), d.key]] as [string, string][]));
  const plants = new Map(ctx.plants.map((p) => [lower(p.name), p.name]));
  const byId = new Map(ctx.positions.map((p) => [p.id, p]));
  const managers = new Map<string, string | null>(ctx.positions.filter((p) => p.email).map((p) => [
    lower(p.email as string),
    (p.reports_to_position_id ? byId.get(p.reports_to_position_id)?.email?.toLowerCase() : null) ?? null,
  ]));
  const seen = new Set<string>();

  const rows: ImportRow[] = data.map(({ cells, line }) => {
    const cell = (k: string) => (cells[header.indexOf(k)] ?? "").trim();
    const errors: string[] = [], warnings: string[] = [];
    const email = lower(cell("email"));
    if (!/^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$/.test(email)) errors.push("Not a valid email address");
    else if (seen.has(email)) errors.push("This email appears twice in the file");
    seen.add(email);
    if (!cell("title")) errors.push("Title is empty");
    const department = depts.get(lower(cell("department"))) ?? null;
    if (!cell("department")) warnings.push("No department: Org health will list this person");
    else if (!department) errors.push(`Unknown department '${cell("department")}'`);
    const plant = plants.get(lower(cell("plant"))) ?? null;
    if (cell("plant") && !plant) errors.push(`Unknown plant '${cell("plant")}'`);
    const dotted: ImportRow["dotted"] = [];
    for (const part of cell("dotted_line").split(";").map((s) => s.trim()).filter(Boolean)) {
      const [kind, ...rest] = part.split(":");
      const k = lower(kind.trim()), target = rest.join(":").trim();
      if (!["line", "project", "area"].includes(k) || !target) {
        errors.push(`Dotted line '${part}' must look like line:Name, project:Title or area:Name`);
        continue;
      }
      const list = k === "line" ? ctx.lines : k === "project" ? ctx.projects : null;
      const found = list?.find((x) => lower(x.name) === lower(target));
      if (list && !found) errors.push(`Dotted line: no ${k} called '${target}'`);
      else dotted.push({ kind: k, label: found?.name ?? target });
    }
    return {
      line, email, title: cell("title"), department, plant, manager_email: lower(cell("manager_email")) || null,
      level: cell("level") || null, name: cell("name") || null, dotted, action: managers.has(email) ? "update" : "create", errors, warnings,
    };
  });

  const emails = new Set(rows.map((r) => r.email));
  const merged = new Map(managers);
  const placed = new Set<string>();
  for (const r of rows) {
    const m = r.manager_email;
    if (m === r.email) { r.errors.push("A person cannot report to themselves"); continue; }
    if (m && !emails.has(m) && !managers.has(m)) r.errors.push(`Manager '${m}' is not in this file or the org chart`);
    if (!placed.has(r.email)) { merged.set(r.email, m); placed.add(r.email); }
  }
  const loops = (start: string) => {
    const walked = new Set<string>();
    for (let n = merged.get(start); n && !walked.has(n); n = merged.get(n)) {
      if (n === start) return true;
      walked.add(n);
    }
    return false;
  };
  for (const r of rows) {
    if (r.manager_email !== r.email && loops(r.email)) r.errors.push("Reporting loop: this person ends up reporting to themselves");
  }
  const bad = rows.filter((r) => r.errors.length).length;
  return { ok: bad === 0, error_count: bad, file_errors: [], rows };
}
