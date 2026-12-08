"use client";
/** The tenant's own supplier list: authorized distributors (for which brands), refurbishers, surplus dealers. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listSuppliers, saveSupplier } from "./api";
import { CONDITIONS, CONDITION_LABEL, KIND_LABEL } from "./logic";
import type { Condition, Supplier, SupplierIn, SupplierKind } from "./types";

const KINDS: SupplierKind[] = ["authorized", "refurbisher", "surplus", "other"];
const BLANK: SupplierIn = { name: "", kind: "authorized", authorized_for: [], conditions: ["new"], email: null, phone: null, contact_name: null, notes: null };

function SupplierForm({ initial, onSaved, onCancel }: { initial?: Supplier; onSaved: () => void; onCancel?: () => void }) {
  const [v, setV] = useState<SupplierIn>(initial ? { ...initial } : BLANK);
  const [brands, setBrands] = useState((initial?.authorized_for ?? []).join(", "));
  const [error, setError] = useState<unknown>(null);
  const toggle = (c: Condition) => setV({ ...v, conditions: v.conditions.includes(c) ? v.conditions.filter((x) => x !== c) : [...v.conditions, c] });
  async function save() {
    setError(null);
    try {
      await saveSupplier({ ...v, name: v.name.trim(), authorized_for: brands.split(",").map((b) => b.trim()).filter(Boolean) }, initial?.id);
      onSaved();
      if (!initial) { setV(BLANK); setBrands(""); }
    } catch (e) { setError(e); }
  }
  return (
    <form className="space-y-3 px-4 py-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name"><Input required value={v.name} maxLength={200} onChange={(e) => setV({ ...v, name: e.target.value })} /></Field>
        <Field label="Kind">
          <Select value={v.kind} onChange={(e) => setV({ ...v, kind: e.target.value as SupplierKind })}>
            {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </Select>
        </Field>
        {v.kind === "authorized" && (
          <Field label="Authorized distributor for" hint="Manufacturers, full names, comma separated. Empty: every brand it sells.">
            <Input value={brands} onChange={(e) => setBrands(e.target.value)} placeholder="Rockwell Automation, Siemens" />
          </Field>
        )}
        <Field label="E-mail" hint="Used for the mail link. Without one you copy the text."><Input type="email" value={v.email ?? ""} onChange={(e) => setV({ ...v, email: e.target.value || null })} /></Field>
        <Field label="Contact"><Input value={v.contact_name ?? ""} onChange={(e) => setV({ ...v, contact_name: e.target.value || null })} /></Field>
        <Field label="Phone"><Input value={v.phone ?? ""} onChange={(e) => setV({ ...v, phone: e.target.value || null })} /></Field>
      </div>
      <fieldset className="flex flex-wrap items-center gap-x-3">
        <legend className="mr-2 text-xs font-medium text-ink-muted">Sells</legend>
        {CONDITIONS.map((c) => (
          <label key={c} className="inline-flex h-10 items-center gap-1.5 text-sm md:h-8">
            <input type="checkbox" className="size-4 accent-accent" checked={v.conditions.includes(c)} onChange={() => toggle(c)} />{CONDITION_LABEL[c]}
          </label>
        ))}
      </fieldset>
      <Field label="Notes"><Input value={v.notes ?? ""} maxLength={2000} onChange={(e) => setV({ ...v, notes: e.target.value || null })} /></Field>
      {error != null && <ErrorNotice error={error} />}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={!v.name.trim() || v.conditions.length === 0}>{initial ? "Save supplier" : "Add supplier"}</Button>
        {onCancel && <Button onClick={onCancel}>Cancel</Button>}
      </div>
    </form>
  );
}

export function SupplierList() {
  const { data, error, reload } = useLoad(() => listSuppliers(false), []);
  const [editing, setEditing] = useState<string | null>(null);
  async function setActive(s: Supplier, active: boolean) {
    await saveSupplier({ ...s, active }, s.id);
    reload();
  }
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_28rem]">
      <div className="min-w-0">
        {error != null ? <ErrorNotice error={error} />
          : !data ? <SkeletonRows rows={4} label="Loading suppliers" />
            : data.length === 0 ? <EmptyState title="No suppliers yet" body="Add the distributors, refurbishers and surplus dealers you buy from. Requests for quote go to suppliers on this list." />
              : (
                <Card aria-label="Suppliers">
                  <ul className="divide-y divide-line">
                    {data.map((s) => (
                      <li key={s.id}>
                        {editing === s.id ? <SupplierForm initial={s} onSaved={() => { setEditing(null); reload(); }} onCancel={() => setEditing(null)} /> : (
                          <div className="flex flex-wrap items-start justify-between gap-2 px-4 py-3">
                            <div className="min-w-0">
                              <p className="flex flex-wrap items-center gap-1.5 text-sm font-semibold text-ink">
                                {s.name}
                                <Badge tone={s.kind === "authorized" ? "success" : "neutral"}>{KIND_LABEL[s.kind]}</Badge>
                                {!s.active && <Badge>Inactive</Badge>}
                              </p>
                              <p className="text-xs text-ink-muted">
                                {[s.kind === "authorized" ? (s.authorized_for.length ? `for ${s.authorized_for.join(", ")}` : "for every brand it sells") : null,
                                  `sells ${s.conditions.join(", ")}`, s.contact_name, s.email ?? "no e-mail", s.phone].filter(Boolean).join(" · ")}
                              </p>
                              {s.notes && <p className="text-xs text-ink-faint">{s.notes}</p>}
                            </div>
                            <div className="flex gap-1.5">
                              <Button size="sm" onClick={() => setEditing(s.id)}>Edit</Button>
                              <Button size="sm" variant="ghost" onClick={() => void setActive(s, !s.active)}>{s.active ? "Deactivate" : "Reactivate"}</Button>
                            </div>
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                </Card>
              )}
      </div>
      <Card aria-label="Add a supplier">
        <CardHeader title="Add a supplier" subtitle="Authorized distributors, refurbishers and surplus dealers are judged differently by the counterfeit-risk rules." />
        <SupplierForm onSaved={reload} />
      </Card>
    </div>
  );
}
