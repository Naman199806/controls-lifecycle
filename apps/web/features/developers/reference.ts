/** The v1 reference, rendered from the OpenAPI document (docs/api/v1.openapi.json, copied here by docs/api/export_v1.py). */
type Param = { in: string; name: string; required?: boolean; description?: string; schema?: { type?: string; enum?: string[] } };
type Op = { summary?: string; description?: string; parameters?: Param[]; requestBody?: unknown };
export type Spec = { paths: Record<string, Record<string, Op>> };

export type RefOp = { method: string; path: string; summary: string; description: string; params: { name: string; where: string; required: boolean; type: string; description: string }[]; hasBody: boolean; group: string };

const METHODS = ["get", "post", "put", "patch", "delete"];

export function groupOf(path: string): string {
  const seg = path.split("/")[2] ?? "";
  return seg === "webhooks" ? "Webhooks" : seg === "assets" ? "Assets" : "Read data";
}

export function operations(spec: Spec): RefOp[] {
  const out: RefOp[] = [];
  for (const [path, item] of Object.entries(spec.paths)) {
    for (const m of METHODS) {
      const op = item[m];
      if (!op) continue;
      out.push({
        method: m.toUpperCase(), path, summary: op.summary ?? "", description: op.description ?? "", hasBody: !!op.requestBody, group: groupOf(path),
        params: (op.parameters ?? []).map((p) => ({ name: p.name, where: p.in, required: !!p.required, type: p.schema?.enum ? p.schema.enum.join(" | ") : (p.schema?.type ?? "string"), description: p.description ?? "" })),
      });
    }
  }
  const order = ["Read data", "Assets", "Webhooks"];
  return out.sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group) || a.path.localeCompare(b.path) || a.method.localeCompare(b.method));
}
