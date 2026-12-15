"use client";
/** The loss tree editor (brief 213): up to three levels, each leaf rolled up to one of the six big losses or planned stops. */
import { useMemo, useState } from "react";
import { Badge, Button, Card, CardHeader, EmptyState, Input, Select } from "@/components/ui/primitives";
import { loss } from "./api";
import { ErrorLine } from "./error-line";
import { errText, PreviewTable, ProposeFields } from "./bits";
import { addChild, asInput, BIG_LOSS_LABEL, BIG_LOSS_ORDER, canAddChild, MAX_DEPTH, pathOf, rename, retire, rows, sameNodes, setBigLoss, TREE_CSV_EXAMPLE } from "./logic";
import type { BigLoss, NodeIn, Overview, Preview, Tree } from "./types";

export function TreeEditor({ plantId, overview, reload }: { plantId: string; overview: Overview; reload: () => void }) {
  const tree = overview.tree;
  const saved = useMemo(() => tree.nodes.map(asInput), [tree.nodes]);
  const [draft, setDraft] = useState<NodeIn[] | null>(null);
  const nodes = draft ?? saved;
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [csv, setCsv] = useState("");
  const [newName, setNewName] = useState("");
  const [adding, setAdding] = useState<string | null>(null);
  const [addName, setAddName] = useState("");
  const [pv, setPv] = useState<Preview | null>(null);
  const [title, setTitle] = useState("");
  const [why, setWhy] = useState("");
  const dirty = draft !== null && !sameNodes(draft, saved);
  const lay = rows(nodes);
  const leaves = lay.filter((r) => r.leaf && !r.retired_into);

  async function run(fn: () => Promise<unknown>, ok: string) {
    setErr(""); setMsg("");
    try { await fn(); setMsg(ok); setDraft(null); setPv(null); reload(); } catch (e) { setErr(errText(e)); }
  }
  const edit = (next: NodeIn[]) => { setDraft(next); setPv(null); setMsg(""); };

  if (!tree.exists) {
    return (
      <div className="space-y-4">
        <EmptyState title="No loss tree yet" body="The plant's own reasons for lost time, each rolled up to one of the six big losses so KPIs compare. Start from a sample you then rename, or import your own list."
          action={<Button variant="primary" onClick={() => void run(() => loss.start(plantId), "Started from the sample tree. Rename it into your plant's words.")}>Start from the sample tree</Button>} />
        <ImportCard csv={csv} setCsv={setCsv} onImport={() => run(() => loss.importTree(plantId, csv), "Imported.")} />
        {err && <ErrorLine text={err} />}{msg && <p role="status" className="text-sm text-success">{msg}</p>}
      </div>
    );
  }

  const live = tree.live;
  return (
    <div className="space-y-4" data-testid="tree-editor">
      {tree.sample && <p role="note" data-testid="sample-note" className="rounded-md border border-warning/40 bg-warning-soft px-3 py-2 text-sm text-ink">This is the <strong>sample tree</strong>, not your plant&apos;s own yet. Rename the reasons into the words your people use, and add the ones that are missing.</p>}
      {live && <p role="note" className="rounded-md border border-info/40 bg-info-soft px-3 py-2 text-sm text-ink">This plant is <strong>live</strong>. A change re-counts past KPIs, so it is sent to Production and Quality to approve, with the before and after numbers.</p>}
      <Card>
        <CardHeader title="Reasons" subtitle={`Up to ${MAX_DEPTH} levels. The last level (the leaf) picks the big loss. Nothing is deleted: a reason is retired into another and its history moves with it.`}
          actions={<div className="flex items-center gap-2">{live ? <Badge tone="info">Live</Badge> : <Badge>Before go-live</Badge>}<Badge>Version {tree.version}</Badge></div>} />
        <ul className="divide-y divide-line" aria-label="Loss tree">
          {lay.map((r) => (
            <li key={r.id} data-testid="reason-row" data-name={r.name} data-leaf={r.leaf ? "1" : "0"} className="flex flex-wrap items-center gap-2 px-4 py-2" style={{ paddingLeft: `${1 + (r.depth - 1) * 1.5}rem` }}>
              {r.retired_into ? (
                <>
                  <span className="text-sm text-ink-muted line-through">{r.name}</span>
                  <Badge>Retired</Badge><span className="text-xs text-ink-muted">counts under {pathOf(nodes, r.retired_into)}</span>
                  <Button size="sm" variant="ghost" onClick={() => edit(retire(nodes, r.id, null))}>Undo</Button>
                </>
              ) : (
                <>
                  <Input aria-label={`Name of ${r.name}`} defaultValue={r.name} maxLength={80} className="h-9 w-56 max-w-full"
                    onBlur={(e) => { const v = e.target.value.trim(); if (v && v !== r.name) edit(rename(nodes, r.id, v)); else e.target.value = r.name; }} />
                  {r.leaf ? (
                    <Select aria-label={`Big loss of ${r.name}`} value={r.big_loss ?? ""} onChange={(e) => edit(setBigLoss(nodes, r.id, e.target.value as BigLoss))} className="h-9 w-52">
                      {BIG_LOSS_ORDER.map((k) => <option key={k} value={k}>{BIG_LOSS_LABEL[k]}</option>)}
                    </Select>
                  ) : <span className="text-xs text-ink-faint">{r.depth === 1 ? "Group" : "Sub-group"}</span>}
                  {canAddChild(lay, r.id) && <Button size="sm" variant="ghost" onClick={() => { setAdding(r.id); setAddName(""); }}>Add under</Button>}
                  {r.leaf && leaves.length > 1 && (
                    <Select aria-label={`Retire ${r.name} into`} value="" onChange={(e) => { if (e.target.value) edit(retire(nodes, r.id, e.target.value)); }} className="h-9 w-44">
                      <option value="">Retire into…</option>
                      {leaves.filter((l) => l.id !== r.id).map((l) => <option key={l.id} value={l.id}>{pathOf(nodes, l.id)}</option>)}
                    </Select>)}
                </>
              )}
              {adding === r.id && (
                <form className="flex w-full items-center gap-2 pl-2" onSubmit={(e) => { e.preventDefault(); if (addName.trim()) { edit(addChild(nodes, r.id, addName, null)); setAdding(null); } }}>
                  <Input aria-label={`New reason under ${r.name}`} autoFocus value={addName} onChange={(e) => setAddName(e.target.value)} maxLength={80} className="h-9 w-56" />
                  <Button type="submit" size="sm" variant="primary" disabled={!addName.trim()}>Add</Button><Button type="button" size="sm" variant="ghost" onClick={() => setAdding(null)}>Cancel</Button>
                </form>)}
            </li>))}
        </ul>
        <form className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3" onSubmit={(e) => { e.preventDefault(); if (newName.trim()) { edit(addChild(nodes, null, newName, "minor_stops")); setNewName(""); } }}>
          <Input aria-label="New top-level reason" placeholder="New top-level reason, e.g. Breakdown" value={newName} onChange={(e) => setNewName(e.target.value)} maxLength={80} className="h-9 w-72 max-w-full" />
          <Button type="submit" size="sm" disabled={!newName.trim()}>Add reason</Button>
        </form>
      </Card>

      {dirty && (
        <Card data-testid="save-bar">
          <div className="space-y-3 p-4">
            {!live ? (
              <div className="flex flex-wrap items-center gap-2"><span className="text-sm text-ink">You have unsaved changes.</span>
                <Button variant="primary" onClick={() => void run(() => loss.save(plantId, draft!), "Saved.")}>Save the tree</Button><Button variant="ghost" onClick={() => setDraft(null)}>Discard</Button></div>
            ) : (
              <>
                <ProposeFields title={title} setTitle={setTitle} why={why} setWhy={setWhy} />
                <div className="flex flex-wrap gap-2">
                  <Button onClick={() => { setErr(""); loss.preview(plantId, "tree", { nodes: draft }).then(setPv, (e) => setErr(errText(e))); }}>Show before and after</Button>
                  <Button variant="primary" disabled={!title.trim() || !why.trim()} onClick={() => void run(() => loss.propose(plantId, { target: "tree", proposed: { nodes: draft }, title, reason: why, submit: true }), "Sent to Production and Quality for approval. See Changes.")}>Send for approval</Button>
                  <Button variant="ghost" onClick={() => setDraft(null)}>Discard</Button>
                </div>
                {pv && <PreviewTable pv={pv} />}
              </>)}
          </div>
        </Card>)}
      {err && <ErrorLine text={err} />}{msg && <p role="status" className="text-sm text-success">{msg}</p>}

      {!live && <ImportCard csv={csv} setCsv={setCsv} onImport={() => run(() => loss.importTree(plantId, csv), "Imported: new reasons were added, existing ones kept.")} />}
      {!live && overview.is_admin && !dirty && (
        <Card><div className="flex flex-wrap items-center justify-between gap-3 p-4">
          <p className="max-w-xl text-sm text-ink-muted">When the plant is happy with its reasons, set the tree live. After that every change is approved by Production and Quality, because it changes past KPIs.</p>
          <Button onClick={() => void run(() => loss.goLive(plantId), "The loss tree is live. Changes now need approval.")}>Set the tree live</Button>
        </div></Card>)}
      <BigLosses tree={tree} />
    </div>
  );
}

function ImportCard({ csv, setCsv, onImport }: { csv: string; setCsv: (v: string) => void; onImport: () => void }) {
  return (
    <Card>
      <CardHeader title="Import a list" subtitle="CSV with level 1, level 2, level 3 and big loss columns. Reasons already in the tree are kept; new ones are added." />
      <div className="space-y-2 px-4 pb-4">
        <textarea aria-label="Loss tree CSV" value={csv} onChange={(e) => setCsv(e.target.value)} rows={4} placeholder={TREE_CSV_EXAMPLE} className="w-full rounded-md border border-line-strong bg-surface p-2 font-mono text-xs text-ink focus:border-accent focus:outline-none" />
        <div className="flex gap-2"><Button disabled={!csv.trim()} onClick={onImport}>Import</Button><Button variant="ghost" onClick={() => setCsv(TREE_CSV_EXAMPLE)}>Use the example</Button></div>
      </div>
    </Card>
  );
}

function BigLosses({ tree }: { tree: Tree }) {
  return (
    <Card>
      <CardHeader title="The six big losses and planned stops" subtitle={tree.rules_source} />
      <ul className="grid gap-2 px-4 pb-4 sm:grid-cols-2" aria-label="Big losses">
        {tree.big_losses.map((b) => (<li key={b.key} className="text-sm"><span className="font-medium text-ink">{b.label}</span> <span className="text-ink-muted">{b.hint}</span></li>))}
      </ul>
    </Card>
  );
}
