"use client";
/** The CAD page: pick a template or start from a proposal, let the AI propose values (optional), edit them,
 *  see the DFM checks (run on the API, cited), build the files, preview in 3D, download, approve.
 *  The AI fills values only; the checks decide; a person approves. Nothing here rates a part or a guard. */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, cx } from "@/components/ui/primitives";
import { ApiError, API_CONFIGURED } from "@/lib/api";
import {
  OFFLINE_CHECKS, approvePart, buildPart, checkParameters, createPart, downloadFile, loadPreview, suggestParameters,
  updatePart, waitForBuild,
} from "./api";
import { ChecksList } from "./checks-list";
import { GlbViewer } from "./glb-viewer";
import { FILE_LABELS, fmtBytes, formErrors, normalize, partStatus, sameParams, withDefaults } from "./logic";
import { ParamForm } from "./param-form";
import type { CadPart, CheckResult, FileKind, Params, SuggestResult, Template, TemplateKey, TemplateList } from "./types";
import { openCreated } from "@/lib/open-created";

type Props = {
  templates: TemplateList;
  part?: CadPart | null;
  start?: { template?: TemplateKey | null; proposalId?: string | null; proposalTitle?: string | null; request?: string };
  onSaved?: (p: CadPart) => void;
};

const FILE_ORDER: FileKind[] = ["step", "pdf", "stl", "glb"];

function describe(e: unknown): string {
  return e instanceof Error ? e.message : "The checks could not run";
}

function toStrings(p: Params): Params {
  return Object.fromEntries(Object.entries(p).map(([k, v]) => [k, String(v)]));
}

export function PartEditor({ templates, part: initial, start, onSaved }: Props) {
  const router = useRouter();
  const [part, setPart] = useState<CadPart | null>(initial ?? null);
  const first = templates.items.find((t) => t.key === (initial?.template ?? start?.template)) ?? templates.items[0];
  const [tplKey, setTplKey] = useState<TemplateKey>(first.key);
  const template: Template = templates.items.find((t) => t.key === tplKey) ?? first;
  const [title, setTitle] = useState(initial?.title ?? "");
  const [values, setValues] = useState<Params>(toStrings(initial?.parameters ?? withDefaults(first)));
  const [reasons, setReasons] = useState<Record<string, string>>(initial?.ai_reasons ?? {});
  const [request, setRequest] = useState(initial?.request ?? start?.request ?? "");
  const [suggestion, setSuggestion] = useState<SuggestResult | null>(null);
  const [suggesting, setSuggesting] = useState(false);
  // live checks and the preview are kept with the key they were made for, so nothing resets state in an effect
  const [live, setLive] = useState<{ key: string; result: CheckResult | null; note: string | null } | null>(null);
  const [busy, setBusy] = useState<null | "save" | "build" | "approve" | "download">(null);
  const [error, setError] = useState<unknown>(null);
  const [loaded, setLoaded] = useState<{ key: string; buf: ArrayBuffer | null } | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [note, setNote] = useState("");
  const proposalId = initial?.proposal_id ?? start?.proposalId ?? null;
  const readOnly = part?.status === "approved";

  const normalized = useMemo(() => normalize(template, values), [template, values]);
  const errors = useMemo(() => formErrors(template, values), [template, values]);
  const hasErrors = Object.keys(errors).length > 0;
  const dirty = !part || part.title !== title.trim() || !sameParams(part.parameters, normalized);
  const key = JSON.stringify([tplKey, normalized]);

  // a saved, unchanged part shows its stored checks; anything else is checked on the API (debounced)
  const stored: CheckResult | null = part && sameParams(part.parameters, normalized) && part.template === tplKey
    ? { template: part.template, parameters: part.parameters, checks: part.checks, passed: part.checks_passed,
        checks_version: part.checks_version, notes: part.notes, dimensions: part.dimensions }
    : null;
  const needsLive = !stored && !hasErrors;
  useEffect(() => {
    if (!needsLive) return;
    let on = true;
    const t = setTimeout(() => {
      checkParameters(tplKey, normalized).then(
        (r) => { if (on) setLive({ key, result: r, note: null }); },
        (e) => { if (on) setLive((cur) => ({ key, result: cur?.result ?? null,
          note: e instanceof ApiError && e.code === "OFFLINE" ? OFFLINE_CHECKS : describe(e) })); },
      );
    }, 350);
    return () => { on = false; clearTimeout(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, needsLive]);
  const check: CheckResult | null = stored ?? live?.result ?? null;
  const checkNote = stored ? null : live?.key === key ? live.note : null;
  const checking = needsLive && live?.key !== key;
  const setCheck = (r: CheckResult) => setLive({ key: JSON.stringify([r.template, r.parameters]), result: r, note: null });

  // 3D preview when files exist for the saved parameters
  const glb = !!part && part.build.files.some((f) => f.kind === "glb");
  const filesKey = part && glb ? `${part.id}:${part.updated_at}` : "";
  useEffect(() => {
    if (!filesKey || !part) return;
    let on = true;
    loadPreview(part.id).then((buf) => { if (on) setLoaded({ key: filesKey, buf }); },
      () => { if (on) setLoaded({ key: filesKey, buf: null }); });
    return () => { on = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filesKey]);
  const preview = filesKey && loaded?.key === filesKey ? loaded.buf : null;

  function pickTemplate(k: TemplateKey) {
    const t = templates.items.find((x) => x.key === k)!;
    setTplKey(k);
    setValues(toStrings(withDefaults(t)));
    setReasons({});
  }

  function change(name: string, value: string) {
    setValues((v) => {
      const next = { ...v, [name]: value };
      if (name === "process") {   // keep the material valid for the new process
        const ok = template.materials.filter((m) => m.processes.includes(value)).map((m) => m.key);
        if (!ok.includes(String(next.material))) next.material = ok[0] ?? next.material;
      }
      return next;
    });
    setReasons((r) => { if (!(name in r)) return r; const n = { ...r }; delete n[name]; return n; });
  }

  async function suggest() {
    setSuggesting(true);
    setError(null);
    try {
      const s = await suggestParameters({ request, template: part ? tplKey : null, proposal_id: proposalId });
      setSuggestion(s);
      if (s.template && s.result) {
        const t = templates.items.find((x) => x.key === s.template)!;
        setTplKey(t.key);
        setValues(toStrings(withDefaults(t, s.result.parameters)));
        setReasons(Object.fromEntries(s.values.map((v) => [v.name, v.reason])));
        setCheck(s.result);
        if (!title.trim()) setTitle(start?.proposalTitle ? `Bracket for: ${start.proposalTitle}`.slice(0, 200) : t.label);
      }
    } catch (e) {
      setError(e);
    } finally {
      setSuggesting(false);
    }
  }

  async function save() {
    setBusy("save");
    setError(null);
    try {
      const name = title.trim() || template.label;
      let saved: CadPart;
      if (part) {
        saved = await updatePart(part.id, { title: name, parameters: normalized });
      } else {
        const fromAi = Object.keys(reasons).length > 0;
        saved = await createPart({ title: name, template: tplKey, parameters: normalized, proposal_id: proposalId,
          origin: fromAi ? "ai" : "manual", request: request.trim() || null, ai_reasons: reasons,
          model: fromAi ? suggestion?.model ?? null : null });
        openCreated(`/cad/${encodeURIComponent(saved.id)}`);
      }
      setPart(saved);
      setTitle(saved.title);
      onSaved?.(saved);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  async function build() {
    if (!part) return;
    setBusy("build");
    setError(null);
    try {
      await buildPart(part.id);
      const done = await waitForBuild(part.id);
      setPart(done);
      onSaved?.(done);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  async function approve() {
    if (!part) return;
    setBusy("approve");
    setError(null);
    try {
      const p = await approvePart(part.id, note.trim());
      setPart(p);
      onSaved?.(p);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  async function download(kind: FileKind) {
    if (!part) return;
    setBusy("download");
    setError(null);
    try { await downloadFile(part.id, kind); } catch (e) { setError(e); } finally { setBusy(null); }
  }

  const status = part ? partStatus(part) : null;
  const checks = check?.checks ?? [];
  const failedCount = checks.filter((c) => c.status === "fail").length;
  const filesReady = !!part && !dirty && part.build.files.length > 0;
  const notes = check?.notes ?? part?.notes ?? template.notes;

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div className="space-y-4">
        {!readOnly && (
          <Card>
            <CardHeader title={part ? "Template" : "1 · Start"} subtitle={part ? template.label
              : "Pick a template, or describe the part and let the AI propose the values."} />
            <div className="space-y-4 px-4 py-3">
              {!part && (
                <fieldset>
                  <legend className="mb-1.5 text-xs font-medium text-ink">Template</legend>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {templates.items.map((t) => (
                      <label key={t.key} className={cx("flex min-h-10 cursor-pointer gap-2 rounded-md border px-3 py-2 text-sm",
                        t.key === tplKey ? "border-accent bg-accent-soft" : "border-line hover:border-line-strong")}>
                        <input type="radio" name="template" className="mt-1 accent-accent"
                          checked={t.key === tplKey} onChange={() => pickTemplate(t.key)} />
                        <span><span className="block font-medium text-ink">{t.label}</span>
                          <span className="block text-xs text-ink-muted">{t.summary}</span></span>
                      </label>
                    ))}
                  </div>
                </fieldset>
              )}
              {start?.proposalTitle && !part && (
                <p className="text-sm text-ink-muted">From proposal: <span className="font-medium text-ink">{start.proposalTitle}</span></p>
              )}
              <Field label="Describe the part (optional)"
                hint="For example: bracket for an M18 prox, 40 mm standoff, bolt to 30x30 profile">
                <textarea value={request} onChange={(e) => setRequest(e.target.value)} maxLength={2000} rows={2}
                  className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none" />
              </Field>
              <div className="flex flex-wrap items-center gap-3">
                <Button type="button" onClick={suggest} disabled={suggesting || (!request.trim() && !proposalId)}>
                  {suggesting ? "Asking the AI…" : "Suggest values"}
                </Button>
                <span className="text-xs text-ink-muted">The AI fills values only. Geometry is code; the checks decide.</span>
              </div>
              {suggestion && (
                <div className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm" aria-live="polite">
                  <p className="flex flex-wrap items-center gap-2">
                    <Badge tone="info">{suggestion.label}</Badge>
                    {suggestion.model && <span className="text-xs text-ink-faint">{suggestion.model}</span>}
                  </p>
                  {suggestion.message && <p className="mt-1 text-ink-muted">{suggestion.message}</p>}
                  {suggestion.template_reason && <p className="mt-1 text-ink">{suggestion.template_reason}</p>}
                  {suggestion.values.length > 0 && (
                    <p className="mt-1 text-ink-muted">{suggestion.values.length} value{suggestion.values.length === 1 ? "" : "s"} filled in below, marked AI. Check each one.</p>
                  )}
                  {suggestion.dropped.length > 0 && (
                    <ul className="mt-1 list-disc pl-5 text-xs text-ink-muted">
                      {suggestion.dropped.map((d, i) => <li key={i}>Dropped {d.name}: {d.reason}</li>)}
                    </ul>
                  )}
                </div>
              )}
            </div>
          </Card>
        )}

        <Card>
          <CardHeader title={readOnly ? "Parameters" : part ? "Parameters" : "2 · Parameters"}
            subtitle={readOnly ? "Approved parts are frozen. Make a new part to change it." : "Millimetres unless shown. Every value is range-checked."} />
          <div className="space-y-3 px-4 py-3">
            <Field label="Part name">
              <Input value={title} maxLength={200} disabled={readOnly} placeholder={template.label}
                onChange={(e) => setTitle(e.target.value)} />
            </Field>
            <ParamForm template={template} values={values} errors={errors} reasons={reasons} disabled={readOnly}
              onChange={change} />
          </div>
          {!readOnly && (
            <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3">
              <Button variant="primary" type="button" onClick={save} disabled={busy !== null || hasErrors || (!!part && !dirty)}>
                {busy === "save" ? "Saving…" : part ? "Save changes" : "Save draft"}
              </Button>
              {part && (
                <Button type="button" onClick={build} disabled={busy !== null || dirty}>
                  {busy === "build" ? "Building files…" : part.build.files.length ? "Rebuild files" : "Build files"}
                </Button>
              )}
              {part && dirty && <span className="text-xs text-ink-muted">Save the changes to re-run the checks and build.</span>}
              {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            </div>
          )}
        </Card>
        {error != null && <ErrorNotice error={error} />}
      </div>

      <div className="space-y-4">
        <Card>
          <CardHeader title="3D preview" subtitle={part?.build.bbox_mm
            ? `Envelope ${part.build.bbox_mm.map((x) => Math.round(x * 10) / 10).join(" x ")} mm · drag to turn, scroll to zoom`
            : "Built from the saved parameters"} />
          <div className="px-4 py-3">
            {preview && !dirty ? (
              <GlbViewer data={preview} className="h-72 md:h-96"
                label={`3D preview of ${part?.title ?? "the part"}`} />
            ) : (
              <div className="flex h-72 items-center justify-center rounded-md border border-dashed border-line-strong bg-surface-sunken px-6 text-center text-sm text-ink-muted md:h-96">
                {busy === "build" || part?.build.state === "queued" ? "Building the STEP, STL, GLB and drawing…"
                  : !part ? "Save the draft, then build the files to see the part in 3D."
                  : dirty ? "Save the changes, then build again."
                  : part.build.state === "failed" ? `The build failed: ${part.build.error ?? "try again"}`
                  : "Build the files to see the part in 3D."}
              </div>
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title="Manufacturability checks"
            subtitle={checking ? "Checking…" : checkNote ?? (check ? (failedCount
              ? `${failedCount} failed · the part cannot be approved until they pass`
              : `All ${checks.length} checks pass`) : "Fix the highlighted values to run the checks")}
            actions={check && !checkNote ? <Badge tone={failedCount ? "danger" : "success"}>{failedCount ? "Fails" : "Passes"}</Badge> : undefined} />
          {check && <ChecksList checks={checks} stale={checking || !!checkNote} />}
          <p className="border-t border-line px-4 py-2 text-xs text-ink-faint">
            Fixed rules with cited sources ({templates.checks_version}). They check that the shop can make it, not that it is
            strong or safe enough for the machine.
          </p>
        </Card>

        <Card>
          <CardHeader title="Drawing notes and key dimensions" />
          <div className="space-y-3 px-4 py-3 text-sm">
            <ul className="space-y-1.5">
              {notes.map((n, i) => (
                <li key={i} className={cx("rounded-md px-3 py-2", n.startsWith("Guard panel") ? "bg-info-soft text-info" : "bg-surface-sunken text-ink")}>{n}</li>
              ))}
            </ul>
            {(check?.dimensions ?? part?.dimensions ?? []).length > 0 && (
              <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1">
                {(check?.dimensions ?? part?.dimensions ?? []).map((d, i) => (
                  <div key={i} className="contents">
                    <dt className="text-ink-muted">{d.label}</dt>
                    <dd className="text-right tabular-nums text-ink">{d.text}</dd>
                  </div>
                ))}
              </dl>
            )}
          </div>
        </Card>

        {part && (
          <Card>
            <CardHeader title="Files and approval"
              actions={status ? <Badge tone={status.tone}>{status.label}</Badge> : undefined} />
            <div className="space-y-4 px-4 py-3">
              {filesReady ? (
                <div className="flex flex-wrap gap-2">
                  {FILE_ORDER.map((k) => {
                    const f = part.build.files.find((x) => x.kind === k);
                    return f ? (
                      <Button key={k} type="button" size="sm" disabled={busy === "download"} onClick={() => download(k)}>
                        {FILE_LABELS[k]} · {fmtBytes(f.bytes)}
                      </Button>
                    ) : null;
                  })}
                </div>
              ) : (
                <p className="text-sm text-ink-muted">No files for these parameters yet.</p>
              )}
              {part.status === "approved" ? (
                <p className="text-sm text-ink">
                  Approved {part.approved_at ? new Date(part.approved_at).toLocaleString() : ""}
                  {part.approval_note && <span className="text-ink-muted"> · {part.approval_note}</span>}
                </p>
              ) : (
                <div className="space-y-3">
                  {part.approve_blockers.length > 0 && !dirty && (
                    <ul className="list-disc pl-5 text-sm text-ink-muted">
                      {part.approve_blockers.map((b, i) => <li key={i}>{b}</li>)}
                    </ul>
                  )}
                  <label className="flex min-h-10 items-start gap-2 text-sm text-ink">
                    <input type="checkbox" className="mt-1" checked={confirm} disabled={!part.can_approve || dirty}
                      onChange={(e) => setConfirm(e.target.checked)} />
                    <span>I checked the drawing, the dimensions and the checks. This is a draft part, not a safety-rated one.</span>
                  </label>
                  <Field label="Note (optional)">
                    <Input value={note} maxLength={1000} disabled={!part.can_approve || dirty} onChange={(e) => setNote(e.target.value)} />
                  </Field>
                  <Button variant="primary" type="button" onClick={approve}
                    disabled={!part.can_approve || dirty || !confirm || busy !== null}>
                    {busy === "approve" ? "Approving…" : "Approve part"}
                  </Button>
                </div>
              )}
              {(part.proposal_id || part.machine_name) && (
                <p className="text-xs text-ink-muted">
                  {part.proposal_title && <>From proposal: {part.proposal_title}. </>}
                  {part.machine_name && part.machine_href && <>Machine: <Link className="underline underline-offset-2" href={part.machine_href}>{part.machine_name}</Link></>}
                </p>
              )}
            </div>
          </Card>
        )}
      </div>
    </div>
  );
}
