"use client";
/**
 * Brief 311: fix what the CAD import got wrong. Edits autosave as drafts (brief 307 versions); publishing makes the draft
 * the line's layout. Editing needs a computer: on a phone, or with read-only access, the drawing is only shown.
 */
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type KeyboardEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, Select } from "@/components/ui/primitives";
import { useAccessView } from "@/features/access/store";
import { accessForPath } from "@/features/access/logic";
import { FloorPlanSwitch } from "@/features/layout-import/switch";
import { useFloorPlan } from "@/features/layout-import/use-floor-plan";
import { getVersion, publish, restore, saveDraft, updateDraft, listVersions, type openEditor } from "./api";
import { Canvas, fitView, type Tool, type View } from "./canvas";
import {
  addLink, canRedo, canUndo, clashText, commit, drawingFrom, emptyDrawing, GRIDS, history, moveItem, placeMachine, redo, removeItem, rotateItem,
  undo, type History, type MachineRef,
} from "./logic";
import { DrawingPanel, ItemPanel, VersionPanel } from "./panel";
import { createDraftWriter, createSaver, isClash, type SaveState } from "./saver";
import type { Drawing, Issue, Saved, Version } from "./types";

export const AUTOSAVE_MS = 5000;

const TOOLS: [Tool, string][] = [["select", "Select"], ["conveyor", "Draw conveyor"], ["zone", "Draw zone"], ["wall", "Draw wall"], ["label", "Add label"], ["link", "Link"]];
const HINT: Record<Tool, string> = {
  select: "Drag to move. The square handle sizes, the round one turns. Arrow keys nudge; Delete removes.",
  conveyor: "Drag from where the belt starts to where it ends.", zone: "Drag a rectangle.", wall: "Drag a rectangle.", label: "Drag a box for the words.",
  link: "Pick the item the product leaves, then the one it goes to.",
};

const PHONE = "(max-width: 1023px)";
const watchSize = (l: () => void) => { const m = window.matchMedia(PHONE); m.addEventListener("change", l); return () => m.removeEventListener("change", l); };

const newId = () => crypto.randomUUID();

export function LayoutEditor({ lineId, initial }: { lineId: string; initial: Awaited<ReturnType<typeof openEditor>> }) {
  const small = useSyncExternalStore(watchSize, () => window.matchMedia(PHONE).matches, () => false);
  const access = useAccessView();
  const pathname = usePathname() ?? "";
  const readOnly = !!access && accessForPath(pathname, access)?.access === "read-only";
  const editable = !small && !readOnly;

  const first = initial.saved;
  const machines: MachineRef[] = initial.machines;
  const [h, setH] = useState<History>(() => history(first ? drawingFrom(first.layout) : emptyDrawing()));
  const historyRef = useRef(h);
  const [opened, setOpened] = useState<Version | null>(first?.layout ?? null);
  const [issues, setIssues] = useState<Issue[]>(first?.issues ?? []);
  const [versions, setVersions] = useState(initial.versions);
  const [save, setSave] = useState<SaveState>({ kind: "idle" });
  const [tool, setTool] = useState<Tool>("select");
  const [grid, setGrid] = useState(100);
  const [selected, setSelected] = useState<string | null>(null);
  const [linkFrom, setLinkFrom] = useState<string | null>(null);
  const [view, setView] = useState<View>(() => fitView(h.present));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState("");
  // Brief 324: the newer draft someone saved over ours, until the person chooses what to do.
  const [theirs, setTheirs] = useState<Version | null>(null);

  const refresh = useCallback(() => { listVersions(lineId).then(setVersions).catch(() => {}); }, [lineId]);
  // The draft being worked on: autosave writes over it. None after publishing, so the next change starts a new one.
  const [draft] = useState(() => {
    const newest = first && first.layout.version === initial.versions[0]?.version ? first.layout : initial.versions[0];
    return createDraftWriter(first?.layout.status === "draft" ? first.layout.version : null, newest ?? { version: 0, revision: 0 }, {
      create: (v: Drawing, seen) => saveDraft(lineId, v, seen), update: (n, v, revision) => updateDraft(lineId, n, v, revision),
    });
  });
  const saver = useMemo(() => createSaver<Drawing, Saved>({
    save: draft.write, delay: AUTOSAVE_MS,
    onState: (s) => {
      setSave(s);
      if (s.kind === "failed" && isClash(s.error)) listVersions(lineId).then((v) => { setVersions(v); setTheirs(v[0] ?? null); }).catch(() => {});
    },
    onSaved: (s) => { setOpened(s.layout); setIssues(s.issues); refresh(); },
  }), [draft, refresh, lineId]);

  // Leaving the page: save what is waiting; closing the tab before that asks first.
  useEffect(() => {
    const ask = (e: BeforeUnloadEvent) => { if (saver.dirty()) e.preventDefault(); };
    window.addEventListener("beforeunload", ask);
    return () => { window.removeEventListener("beforeunload", ask); if (saver.dirty()) void saver.flush().catch(() => {}); };
  }, [saver]);

  const move = useCallback((next: History) => {
    if (next === historyRef.current) return;
    historyRef.current = next;
    setH(next);
    setNotice("");
    setError(null);
    saver.change(next.present);
  }, [saver]);
  const apply = useCallback((fn: (d: Drawing) => Drawing) => move(commit(historyRef.current, fn(historyRef.current.present))), [move]);

  const load = (s: Saved) => {
    saver.reset();
    draft.use(s.layout.status === "draft" ? s.layout.version : null, s.layout);
    const next = history(drawingFrom(s.layout));
    historyRef.current = next;
    setH(next);
    setOpened(s.layout);
    setIssues(s.issues);
    setSelected(null);
    setView(fitView(next.present));
  };

  const run = async (job: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setNotice("");
    try { await job(); } catch (e) { if (!isClash(e)) setError(e); } finally { setBusy(false); refresh(); }
  };

  const doPublish = () => run(async () => {
    const saved = await saver.flush();
    const version = saved?.layout.version ?? opened?.version;
    if (!version || saved?.issues.length) return;
    setOpened(await publish(lineId, version));
    draft.use(null);
    setNotice(`Version ${version} is published.`);
  });

  const doRestore = (version: number) => run(async () => {
    await saver.flush();
    load(await restore(lineId, version));
    setNotice(`Version ${version} restored as a new draft. Publish it to use it.`);
  });

  const keepMine = () => run(async () => {
    draft.use(null, theirs!);
    setTheirs(null);
    saver.change(historyRef.current.present);
    const saved = await saver.flush();
    if (saved) setNotice(`Your changes are saved as a new draft, version ${saved.layout.version}. Theirs stays in the history.`);
  });

  // A newest version that was already published has no draft to write over: the next change starts one.
  const loadTheirs = () => run(async () => {
    load(await getVersion(lineId, theirs!.version));
    setTheirs(null);
  });

  const linkPick = (id: string) => {
    if (!linkFrom) return setLinkFrom(id);
    if (linkFrom !== id) apply((d) => addLink(d, newId(), linkFrom, id));
    setLinkFrom(null);
  };

  const place = (m: MachineRef) => {
    const id = newId();
    apply((d) => placeMachine(d, id, m, [view.x + view.w / 2, view.y + view.h / 2]));
    setSelected(id);
    setTool("select");
  };

  const itemKey = (e: KeyboardEvent, id: string) => {
    if (!editable) return;
    const step = (grid || 10) * (e.shiftKey ? 10 : 1);
    const by: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (tool === "link" && (e.key === "Enter" || e.key === " ")) linkPick(id);
    else if (by[e.key]) apply((d) => moveItem(d, id, ...by[e.key], grid));
    else if (e.key === "Delete" || e.key === "Backspace") { apply((d) => removeItem(d, id)); setSelected(null); }
    else if (e.key.toLowerCase() === "r" && !e.ctrlKey && !e.metaKey) apply((d) => rotateItem(d, id, e.shiftKey ? -90 : 90));
    else return;
    e.preventDefault();
  };

  // Undo, redo and Escape work anywhere on the page except inside a box being typed in.
  useEffect(() => {
    if (!editable) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if ((e.target as Element | null)?.closest?.("input, textarea, select, [role=dialog]")) return;
      const k = e.key.toLowerCase(), mod = e.ctrlKey || e.metaKey;
      if (e.key === "Escape") { setTool("select"); setLinkFrom(null); setSelected(null); return; }
      if (!mod || (k !== "z" && k !== "y")) return;
      e.preventDefault();
      move(k === "y" || e.shiftKey ? redo(historyRef.current) : undo(historyRef.current));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [editable, move]);

  const drawing = h.present;
  const plan = useFloorPlan(lineId, drawing.background);
  const item = drawing.items.find((i) => i.id === selected);
  const flagged = useMemo(() => new Set(issues.flatMap((i) => i.item_ids)), [issues]);
  const unpublished = save.kind === "unsaved" || save.kind === "failed" || save.kind === "saving" || opened?.status === "draft";
  const status = save.kind === "saving" ? "Saving draft…" : save.kind === "unsaved" ? "Unsaved changes" : save.kind === "failed" ? "Not saved"
    : !opened ? "Nothing saved yet" : opened.status === "draft" ? `Draft saved as version ${opened.version}` : `Published version ${opened.version}`;

  const zoom = (k: number) => setView((v) => ({ x: v.x + (v.w * (1 - k)) / 2, y: v.y + (v.h * (1 - k)) / 2, w: v.w * k, h: v.h * k }));

  return (
    <div className="space-y-3">
      {!editable && (
        <p className="rounded-md border border-line bg-surface px-3 py-2 text-sm">
          {readOnly ? "You can look at this layout but not change it." : "Editing needs a computer. You can view the layout here."}
        </p>
      )}
      {editable && (
        <div role="toolbar" aria-label="Layout tools" className="flex flex-wrap items-center gap-2">
          {TOOLS.map(([t, label]) => (
            <Button key={t} data-read-ok size="sm" variant={tool === t ? "primary" : "secondary"} aria-pressed={tool === t}
              onClick={() => { setTool(t); setLinkFrom(null); if (t !== "select") setSelected(null); }}>{label}</Button>
          ))}
          <Button size="sm" onClick={() => move(undo(historyRef.current))} disabled={!canUndo(h)}>Undo</Button>
          <Button size="sm" onClick={() => move(redo(historyRef.current))} disabled={!canRedo(h)}>Redo</Button>
          <div className="w-40">
            <Select aria-label="Snap to grid" value={grid} onChange={(e) => setGrid(Number(e.target.value))}>
              {GRIDS.map((g) => <option key={g} value={g}>{g ? `Snap ${g} mm` : "Snap off"}</option>)}
            </Select>
          </div>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Button size="sm" onClick={() => zoom(1 / 1.25)}>Zoom in</Button>
          <Button size="sm" onClick={() => zoom(1.25)}>Zoom out</Button>
          <Button size="sm" onClick={() => setView(fitView(drawing))}>Fit</Button>
          <span className="text-xs text-ink-muted">Floor {drawing.width_mm / 1000} m by {drawing.depth_mm / 1000} m</span>
          <FloorPlanSwitch plan={plan} />
        </div>
        {editable && (
          <div className="flex items-center gap-2">
            <span role="status" data-testid="save-status" className="text-sm text-ink-muted">{status}</span>
            <Button size="sm" disabled={busy || !!theirs || save.kind === "saving" || !saver.dirty()} onClick={() => run(async () => { await saver.flush(); })}>Save draft</Button>
            <Button size="sm" variant="primary" disabled={busy || !!theirs || !unpublished || issues.length > 0} onClick={doPublish}>Publish</Button>
          </div>
        )}
      </div>
      {save.kind === "failed" && !isClash(save.error) && <ErrorNotice error={save.error} />}
      {theirs && editable && (
        <div role="alert" data-testid="draft-clash" className="space-y-2 rounded-md border border-danger bg-danger-soft px-3 py-2 text-sm text-ink">
          <p>{clashText(theirs)}</p>
          <p>Keep yours as a new draft (theirs stays in the history), or load theirs and lose your unsaved changes.</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" disabled={busy} onClick={keepMine}>Keep mine as a new draft</Button>
            <Button size="sm" disabled={busy} onClick={loadTheirs}>Load theirs</Button>
          </div>
        </div>
      )}
      {error != null && <ErrorNotice error={error} />}
      {notice && <p role="status" className="rounded-md border border-line bg-success-soft px-3 py-2 text-sm text-ink">{notice}</p>}
      {issues.length > 0 && (
        <Card aria-label="Fix before publishing" className="border-danger p-3">
          <p className="text-sm font-semibold text-danger">Fix before publishing</p>
          <ul className="mt-1 list-disc pl-5 text-sm text-ink">
            {issues.map((i, n) => (
              <li key={`${i.code}-${n}`}>
                <button type="button" className="text-left underline" onClick={() => { setTool("select"); setSelected(i.item_ids[0] ?? null); }}>{i.message}</button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <Canvas drawing={drawing} view={view} onView={setView} tool={editable ? tool : "select"} grid={editable ? grid : 0} selected={selected}
            linkFrom={linkFrom} flagged={flagged} editable={editable} newId={newId} onSelect={setSelected} onLinkPick={linkPick}
            onCommit={(next) => apply(() => next)} onKey={itemKey} underlay={plan.underlay} />
          {editable && <p className="mt-1 text-xs text-ink-muted">{HINT[tool]}{linkFrom ? " Now pick the second item." : ""}</p>}
          {!drawing.items.length && <p className="mt-2 text-sm text-ink-muted">No layout yet. Import the plant&apos;s CAD floor plan, or place machines and draw here.</p>}
        </div>
        {!small && (
          <div className="w-72 shrink-0 space-y-3">
            {editable && (item
              ? <ItemPanel key={item.id} drawing={drawing} item={item} machines={machines} apply={apply} />
              : <DrawingPanel drawing={drawing} machines={machines} apply={apply} onPlace={place} />)}
            <VersionPanel versions={versions} open={opened?.version ?? null} onRestore={doRestore} busy={busy || !!theirs} editable={editable} />
          </div>
        )}
      </div>
    </div>
  );
}
