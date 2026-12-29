"use client";
/** Admin › Collectors (brief 302): update, configure and diagnose every collector without visiting the plant. Racklore staff see
 *  every plant and manage releases; a plant's owners and admins see their own. The collector pulls; we never connect to it,
 *  and no setting here can make it write to a plant system. */
import { ConfirmDialog } from "@/components/ui/dialog";
import { ErrorNotice } from "@/components/ui/error-notice";
import Link from "next/link";
import { useApiKeysT } from "@/lib/i18n/apikeys";
import { PlantPcLines } from "@/features/plant-pc/plant-pc-lines";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { useState } from "react";
import { askDiagnostics, getBundle, getCollector, listCollectors, listReleases, pushConfig, revertConfig, setReleasePaused, setRing, setStage, setUpdatesPaused } from "./api";
import { STAGE_LABEL, ago, configState, isSilent, offerState, parseDocument, releaseNote, toText, updateReason, updateState } from "./logic";
import type { Collector, CollectorDetail, ReleaseList, Ring } from "./types";

type Ask = { title: string; body: string; label: string; run: () => Promise<unknown> } | null;

function Row({ c, staff, now, open, onOpen }: { c: Collector; staff: boolean; now: number; open: boolean; onOpen: () => void }) {
  const config = configState(c);
  const update = updateState(c);
  const reason = updateReason(c);
  const offer = offerState(c);
  const { t } = useApiKeysT();
  return (
    <tr>
      <Td className="font-medium">{staff ? `${c.tenant} · ${c.site}` : c.site}
        {c.opens_every_line && (
          <div className="mt-1 font-normal">
            <Badge tone="accent">{t("apikeys.every_line")}</Badge>
            {!staff && c.key_id && <Link className="flex min-h-10 items-center text-sm text-accent underline" href={`/settings/api-keys?tie=${c.key_id}`}>{t("apikeys.fleet_tie")}</Link>}
          </div>
        )}
      </Td>
      <Td><span className="font-mono text-xs">{c.version}</span>{update && <div className="mt-1"><Badge tone={update.tone}>{update.label}</Badge></div>}{offer && <div className="mt-1"><Badge tone={offer.tone}>{offer.label}</Badge></div>}{reason && <p className="mt-1 max-w-64 break-words text-xs text-ink-muted">{reason}</p>}</Td>
      <Td>{c.ring === "canary" ? "Canary" : "Stable"}</Td>
      <Td>{ago(c.last_heartbeat, now)}{isSilent(c, now) && <div className="mt-1"><Badge tone="danger">Silent</Badge></div>}</Td>
      <Td><Badge tone={config.tone}>{config.label}</Badge></Td>
      <Td><Button aria-expanded={open} aria-label={`Manage ${c.site}`} onClick={onOpen}>{open ? "Close" : "Manage"}</Button></Td>
    </tr>
  );
}

function ConfigEditor({ detail, busy, onSend }: { detail: CollectorDetail; busy: boolean; onSend: (document: Record<string, unknown>, note: string) => void }) {
  const [text, setText] = useState(() => toText(detail.configs[0]?.document ?? { read: {}, blocked_windows: [] }));
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState("");
  return (
    <form className="space-y-3 px-4 py-3" onSubmit={(e) => {
      e.preventDefault();
      const parsed = parseDocument(text);
      setProblem("error" in parsed ? parsed.error : "");
      if ("document" in parsed) onSend(parsed.document, note);
    }}>
      <Field label="Config (tag map, read settings, blocked windows)" hint="Only reading can be set here. Anything else is refused by the server and by the collector.">
        <textarea className="min-h-56 w-full rounded-md border border-line-strong bg-surface p-3 font-mono text-xs text-ink focus:border-focus focus:outline-2 focus:outline-focus"
          spellCheck={false} value={text} onChange={(e) => setText(e.target.value)} />
      </Field>
      {problem && <p role="alert" className="text-sm text-danger">{problem}</p>}
      <Field label="What changed and why"><Input value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} /></Field>
      <Button type="submit" variant="primary" disabled={busy}>Send to collector</Button>
    </form>
  );
}

function Detail({ id, staff, onChanged }: { id: string; staff: boolean; onChanged: () => void }) {
  const { data, error, reload } = useLoad(() => getCollector(id), [id]);
  const [failure, setFailure] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const [ask, setAsk] = useState<Ask>(null);
  const [bundle, setBundle] = useState("");

  if (error) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={3} />;
  const c = data.collector;
  const act = async (run: () => Promise<unknown>, message: string) => {
    setBusy(true); setFailure(null); setDone("");
    try { await run(); setDone(message); reload(); onChanged(); }
    catch (e) { setFailure(e); }
    finally { setBusy(false); }
  };
  return (
    <section aria-label={`${c.site} collector`} className="space-y-4">
      {failure ? <ErrorNotice error={failure} /> : null}
      <p role="status" className="text-sm text-success">{done}</p>
      {c.config_error && <p className="text-sm text-danger">The collector kept its old config: {c.config_error}</p>}
      {updateReason(c) && <p className="text-sm text-danger">Last update: {updateReason(c)}</p>}

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <Button disabled={busy} onClick={() => act(() => setUpdatesPaused(id, !c.updates_paused), c.updates_paused ? "Updates resumed." : "Updates paused. This collector stays on its version.")}>
          {c.updates_paused ? "Resume updates" : "Pause updates"}
        </Button>
        <span className="text-ink-muted">{c.updates_paused ? "Held on its version until you resume." : "Blocked windows in the config set the times it must not update."}</span>
      </div>

      {staff && (
        <div className="max-w-xs">
          <Field label="Update ring" hint="Canary sites get a release first.">
            <Select value={c.ring} disabled={busy} onChange={(e) => act(() => setRing(id, e.target.value as Ring), "Ring changed.")}>
              <option value="stable">Stable</option>
              <option value="canary">Canary</option>
            </Select>
          </Field>
        </div>
      )}

      <Card>
        <CardHeader title={`Config for ${c.site}`} subtitle="The collector picks up a new version on its next check-in, within a minute." />
        <ConfigEditor key={data.configs[0]?.version ?? 0} detail={data} busy={busy}
          onSend={(document, note) => act(() => pushConfig(id, document, note), "Saved as a new version. Waiting for the collector.")} />
      </Card>

      <Card>
        <CardHeader title="Versions" subtitle="Every change is kept and recorded in the audit trail." />
        {data.configs.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No config has been sent. The collector uses its local file.</p> : (
          <ul className="divide-y divide-line" aria-label="Config versions">
            {data.configs.map((v, i) => (
              <li key={v.version} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm">
                <span><span className="font-medium">v{v.version}</span> <span className="text-ink-muted">{v.note || "No note"} · {new Date(v.created_at).toLocaleString("en-US")}</span></span>
                {i > 0 && <Button disabled={busy} onClick={() => setAsk({ title: `Revert to version ${v.version}?`, body: "This sends a new version that copies the old one.",
                  label: "Revert", run: () => act(() => revertConfig(id, v.version), `Reverted to version ${v.version}.`) })}>Revert to v{v.version}</Button>}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card>
        <CardHeader title="Diagnostics" subtitle="Logs, versions, buffer, clock and connection tests, with secrets and IP addresses removed. Kept 30 days."
          actions={<Button disabled={busy} onClick={() => act(() => askDiagnostics(id), "Asked. The collector sends it on its next check-in.")}>Request diagnostics</Button>} />
        {data.diagnostics.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No bundles yet.</p> : (
          <ul className="divide-y divide-line" aria-label="Diagnostics bundles">
            {data.diagnostics.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm">
                <span>{new Date(d.requested_at).toLocaleString("en-US")}</span>
                {d.received_at ? <Button disabled={busy} onClick={() => act(async () => setBundle(toText((await getBundle(id, d.id)).bundle)), "Bundle opened.")}>View bundle</Button>
                  : <Badge tone="info">Waiting for the collector</Badge>}
              </li>
            ))}
          </ul>
        )}
        {bundle && <pre tabIndex={0} aria-label="Diagnostics bundle" className="max-h-96 overflow-auto border-t border-line p-4 text-xs">{bundle}</pre>}
      </Card>

      <ConfirmDialog open={ask !== null} onOpenChange={(o) => !o && setAsk(null)} title={ask?.title ?? ""} description={ask?.body}
        confirmLabel={ask?.label} onConfirm={() => { void ask?.run(); }} />
    </section>
  );
}

function Releases() {
  const { data, error, reload } = useLoad(listReleases, []);
  const [failure, setFailure] = useState<unknown>(null);
  const [ask, setAsk] = useState<Ask>(null);
  const run = (call: () => Promise<unknown>) => async () => {
    setFailure(null);
    try { await call(); reload(); } catch (e) { setFailure(e); }
  };
  const change = (version: string, stage: "all" | "halted") => run(() => setStage(version, stage));
  const list: ReleaseList["items"] = data?.items ?? [];
  return (
    <Card>
      <CardHeader title="Releases" subtitle="Signed offline. Each collector refuses a missing or wrong signature and any older version, and goes back by itself if a new one is not healthy in 5 minutes." />
      {error ? <ErrorNotice error={error} /> : failure ? <ErrorNotice error={failure} /> : null}
      {!data && !error ? <SkeletonRows rows={2} /> : list.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No releases published.</p> : (
        <ul className="divide-y divide-line" aria-label="Releases">
          {list.map((r) => (
            <li key={r.version} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm">
              <span className="flex flex-wrap items-center gap-2"><span className="font-mono">{r.version}</span>
                <Badge tone={r.stage === "halted" ? "danger" : r.stage === "all" ? "success" : "info"}>{STAGE_LABEL[r.stage]}</Badge>
                {releaseNote(r) && <span className="text-ink-muted">{releaseNote(r)}</span>}
                {r.blockers.length > 0 && <span className="text-ink-muted">Not ready for every site: {r.blockers.join("; ")}</span>}</span>
              {r.stage !== "halted" && (
                <span className="flex flex-wrap gap-2">
                  {r.stage === "canary" && <Button disabled={r.blockers.length > 0} onClick={() => setAsk({ title: `Send ${r.version} to every site?`,
                    body: "Collectors install it outside their blocked windows.", label: "Send to all", run: change(r.version, "all") })}>Send {r.version} to all</Button>}
                  <Button onClick={run(() => setReleasePaused(r.version, !r.paused))}>{r.paused ? "Resume" : "Pause"} {r.version}</Button>
                  <Button variant="danger" onClick={() => setAsk({ title: `Halt ${r.version}?`, body: "No collector will be offered it again. Sites already on it stay on it.",
                    label: "Halt", run: change(r.version, "halted") })}>Halt {r.version}</Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      <ConfirmDialog open={ask !== null} onOpenChange={(o) => !o && setAsk(null)} title={ask?.title ?? ""} description={ask?.body}
        confirmLabel={ask?.label} onConfirm={() => { void ask?.run(); }} />
    </Card>
  );
}

export function FleetView() {
  const { data, error, reload } = useLoad(listCollectors, []);
  const [open, setOpen] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  return (
    <div className="space-y-5">
      <PageHeader title="Collectors" description="Every installed collector: its version, when we last heard from it, and what is waiting to be applied."
        actions={<Button size="sm" onClick={() => { setNow(Date.now()); reload(); }}>Refresh</Button>} />
      {error ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={4} /> : data.items.length === 0 ? (
        <EmptyState title="No collector has checked in yet" body="A collector appears here after its first check-in." />
      ) : (
        <Table caption="Collectors">
          <thead><tr><Th>{data.staff ? "Plant · site" : "Site"}</Th><Th>Version</Th><Th>Ring</Th><Th>Last heartbeat</Th><Th>Config</Th><Th><span className="sr-only">Manage</span></Th></tr></thead>
          <tbody>{data.items.map((c) => <Row key={c.id} c={c} staff={data.staff} now={now} open={open === c.id} onOpen={() => setOpen(open === c.id ? null : c.id)} />)}</tbody>
        </Table>
      )}
      {data && data.items.length > 0 && (
        <PlantPcLines entries={data.items.map((c) => ({ key: c.id, label: data.staff ? `${c.tenant} · ${c.site}` : c.site, pc: c.pc }))} />
      )}
      {open && data && <Detail key={open} id={open} staff={data.staff} onChanged={reload} />}
      {data?.staff && <Releases />}
    </div>
  );
}
