"use client";
/**
 * Briefs 311 and 349: draw the line's floor. The floor fills the screen, a bar at what is picked holds what can be done to
 * it, and checks run while drawing. Edits autosave as drafts (brief 307 versions); publishing makes the draft the line's
 * layout. Editing needs a tablet (768 px) or wider: on a phone, or with read-only access, the drawing is only shown.
 *
 * Belts (brief 351) are in ./belts: they follow every change made here.
 *
 * Saving is in ./use-saving, the checks' rules in ./logic, gestures in ./canvas, what is picked and its keys in
 * ./use-selection (brief 350), the lists and bars in their own files.
 */
import dynamic from "next/dynamic";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type KeyboardEvent } from "react";
import { useShell } from "@/components/shell/shell-state";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button } from "@/components/ui/primitives";
import { accessForPath } from "@/features/access/logic";
import { useAccessView } from "@/features/access/store";
import { useMayChange } from "@/features/write-access/needs";
import { FloorPlanSwitch } from "@/features/layout-import/switch";
import { useFloorPlan } from "@/features/layout-import/use-floor-plan";
import { getVersion, pendingReview, type openEditor } from "./api";
import { addBelt, attachBelts, attachOffers, beltOf, followBelts, joinAt, joinOffers, type Join } from "./belts";
import { Canvas, type CanvasHandle } from "./canvas";
import { Checks, Offers } from "./checks";
import { CopyLine } from "./copy-line-panel";
import {
  bounds, canRedo, canUndo, centre, clashText, commit, drawingFrom, emptyDrawing, freeSpot, history, liveChecks,
  placeMachine, redo, snap, undo, type Check, type History, type MachineRef, type ShapeKind,
} from "./logic";
import { Library, type Picked } from "./library";
import { FloorSettings, NumbersPanel, SidePanel, itemName, TAP } from "./panel";
import { PickedBar } from "./picked";
import { isClash } from "./saver";
import { addPart, clearChecks, guesses, guessText, markSized, PARTS, placeAll, placeSized } from "./sizes";
import { EmptyFloor } from "./start";
import { ThreeDButton, TopBar, ZoomBar } from "./tools";
import type { Drawing, Item, Review } from "./types";
import { formatLength, grids } from "./units";
import { useSaving } from "./use-saving";
import { useSizes } from "./use-sizes";
import { useSelection } from "./use-selection";
import { useUnit } from "./use-unit";
import { fitView, zoomAt, type View } from "./view";

export { AUTOSAVE_MS } from "./use-saving";

/* Brief 353: each of these is fetched only when it is first opened, so the editor itself is no heavier. */
const loading = () => <p role="status" className="text-sm text-ink-muted">Loading</p>;
const Draft3D = dynamic(() => import("./draft-3d"), { ssr: false, loading });
const PublishDialog = dynamic(() => import("./publish-dialog"), { ssr: false });
const CompareView = dynamic(() => import("./compare-view"), { ssr: false });
const PrintView = dynamic(() => import("./print-view"), { ssr: false });
const Versions = dynamic(() => import("./versions"), { ssr: false, loading });

type Sheet = { kind: "publish"; review: Review | null } | { kind: "compare"; from: number; to: number } | { kind: "print"; drawing: Drawing; draft: boolean; version: number };
const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

const HINT: Record<ShapeKind, string> = {
  conveyor: "Drag from where the belt starts to where it ends.", zone: "Drag a rectangle.", wall: "Drag a rectangle.", label: "Drag a box for the words.",
};

/* A phone only looks. Below 1024 px the floor needs the room: the side menu folds and the bar goes under the drawing. */
const PHONE = "(max-width: 767px)", NARROW = "(max-width: 1023px)";
const useMedia = (query: string) => useSyncExternalStore(
  useCallback((l: () => void) => { const m = window.matchMedia(query); m.addEventListener("change", l); return () => m.removeEventListener("change", l); }, [query]),
  () => window.matchMedia(query).matches, () => false,
);

const newId = () => crypto.randomUUID();

export function LayoutEditor({ lineId, lineName = "Line", initial, onImport }: { lineId: string; lineName?: string; initial: Awaited<ReturnType<typeof openEditor>>; onImport: () => void }) {
  const small = useMedia(PHONE), narrow = useMedia(NARROW);
  const { setCompact } = useShell();
  useEffect(() => {
    if (!narrow) return;
    setCompact(true);
    return () => setCompact(false);
  }, [narrow, setCompact]);
  const access = useAccessView();
  const pathname = usePathname() ?? "";
  const readOnly = !!access && accessForPath(pathname, access)?.access === "read-only";
  const editable = !small && !readOnly;

  const machines: MachineRef[] = initial.machines;
  const [h, setH] = useState<History>(() => history(initial.saved ? drawingFrom(initial.saved.layout) : emptyDrawing()));
  const historyRef = useRef(h);
  const [opening] = useState(() => h.present);
  const drawing = h.present;

  const [draw, setDraw] = useState<ShapeKind | null>(null);
  const [joins, setJoins] = useState<Join[]>([]);
  const [panel, setPanel] = useState<"numbers" | "more" | "copy" | null>(null);
  const [view, setView] = useState<View>(() => fitView(opening));
  const [snapStep, setSnapStep] = useState(2);
  const [wanted, setWanted] = useState<{ id: string } | null>(null);
  const [started, setStarted] = useState(false);
  const [threeD, setThreeD] = useState(false);
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [justPublished, setJustPublished] = useState(false);
  const canvas = useRef<CanvasHandle>(null);
  const live = useRef<((moving: readonly Item[] | null) => void) | null>(null);
  const onLive = useCallback((moving: readonly Item[] | null) => live.current?.(moving), []);
  const guessed = useRef(0);
  const unit = useUnit();
  const grid = grids(unit)[snapStep] ?? 0;

  const onLoad = (next: Drawing) => {
    historyRef.current = history(next);
    setH(historyRef.current);
    select([]);
    setJoins([]);
    setView(fitView(next));
  };
  const saving = useSaving({ lineId, initial, shown: opening, current: () => historyRef.current.present, onLoad });
  const { change } = saving;

  const changed = useRef<(before: Drawing, after: Drawing) => void>(() => {});   // says what a change did
  const move = useCallback((next: History) => {
    if (next === historyRef.current) return;
    const before = historyRef.current.present;
    historyRef.current = next;
    setH(next);
    change(next.present);
    setJoins(joinOffers(before, next.present));
    changed.current(before, next.present);
  }, [change]);
  // A size a person changed, by handle or by typing, is theirs from then on.
  const apply = useCallback((fn: (d: Drawing) => Drawing) => {
    const now = historyRef.current.present;
    move(commit(historyRef.current, followBelts(now, markSized(now, fn(now)))));
  }, [move]);
  const current = useCallback(() => historyRef.current.present, []);
  const sel = useSelection({
    drawing, current, apply, newId, grid, unit, editable,
    onUndo: () => move(undo(historyRef.current)), onRedo: () => move(redo(historyRef.current)),
    onEscape: () => { setDraw(null); setPanel(null); },
  });
  const { selected, select } = sel;
  useEffect(() => { changed.current = sel.changed; }, [sel.changed]);

  const chosen = drawing.items.filter((i) => selected.includes(i.id));
  const item = chosen.length === 1 ? chosen[0] : undefined;
  const link = chosen.length ? undefined : drawing.links.find((l) => l.id === selected[0]);
  const plan = useFloorPlan(lineId, drawing.background);

  useEffect(() => {
    // Unread (offline, or the server is down) just means no banner: the server holds the request.
    pendingReview(lineId).then(setReview, () => {});
  }, [lineId, saving.versions]);
  const { allowed: mayPublish } = useMayChange("plant_settings.publish_layout");
  const published = saving.versions.find((v) => v.current);
  // The one published before the current one: where "go back" goes.
  const before = saving.versions.filter((v) => v.status === "published" && !v.current)
    .sort((a, b) => (b.published_at ?? "").localeCompare(a.published_at ?? ""))[0];
  const print = async (version: number) => {
    const got = version === saving.opened?.version ? null : await getVersion(lineId, version);
    setSheet({ kind: "print", version, drawing: got ? drawingFrom(got.layout) : current(),
      draft: got ? got.layout.status === "draft" : saving.unpublished });
  };

  // Checks run on the drawing as it is, not on what was last saved. The server has the last word once it has seen it.
  const running = useMemo(() => [...liveChecks(drawing, machines), ...clearChecks(drawing)], [drawing, machines]);
  const checks: Check[] = useMemo(() => {
    if (running.some((c) => c.blocks) || saving.checked.of !== drawing) return running;
    return [...saving.checked.issues.map((i) => ({ code: i.code as Check["code"], message: i.message, blocks: true, item_ids: i.item_ids })), ...running];
  }, [running, saving.checked, drawing]);
  const blocked = checks.some((c) => c.blocks);
  const flagged = useMemo(() => new Set(checks.filter((c) => c.blocks).flatMap((c) => c.item_ids)), [checks]);
  const known = useSizes(lineId, machines, editable);
  const sizes = useMemo(() => new Map(known.list.map((s) => [s.machine_id, s])), [known.list]);
  const flow = useMemo(() => new Map(known.list.map((s, n) => [s.machine_id, n])), [known.list]);
  const missing = machines.filter((m) => !drawing.items.some((i) => i.machine_id === m.id))
    .sort((a, b) => (flow.get(a.id) ?? 0) - (flow.get(b.id) ?? 0));
  const unsure = guesses(drawing);
  const offers = useMemo(() => (editable ? attachOffers(drawing) : []), [drawing, editable]);

  /** A belt and its link, pulled or chosen. */
  const pull = (from: string, to: string) => {
    const next = addBelt(historyRef.current.present, from, to, newId);
    apply(() => next);
    // The machine it went to is picked, so the next belt can be pulled straight on.
    select([to]);
  };

  const place = async (what: Picked, drop?: { x: number; y: number }) => {
    const at = drop ? canvas.current?.floorAt(drop.x, drop.y) : null;
    if (drop && !at) return;
    const id = newId();
    const size = "machine" in what ? (await known.ready()).get(what.machine.id) : undefined;
    const [w, depth] = "part" in what ? [PARTS[what.part].w, PARTS[what.part].d] : [size?.width_mm ?? 2000, size?.depth_mm ?? 2000];
    apply((d) => {
      const spot: [number, number] = at ? [snap(at[0] - w / 2, grid), snap(at[1] - depth / 2, grid)]
        : freeSpot(d, [view.x + view.w / 2 - w / 2, view.y + view.h / 2 - depth / 2], Math.max(w, depth));
      if ("part" in what) return addPart(d, id, what.part, spot);
      const next = size ? placeSized(d, id, what.machine, spot, size) : placeMachine(d, id, what.machine, spot);
      // Dropped on a belt: it joins the line there, in the same step, so one undo takes it all back.
      return at ? joinAt(next, id, newId) : next;
    });
    setDraw(null);
    select([id]);
  };

  const putAll = async () => {
    const got = await known.ready();
    const next = placeAll(historyRef.current.present, missing, got, newId);
    apply(() => next);
    setView(fitView(next));
  };

  /** Each press shows the next machine whose size is still a guess. */
  const nextGuess = () => {
    const it = unsure[guessed.current++ % unsure.length];
    pickCheck({ code: "not_connected", message: "", blocks: false, item_ids: [it.id] });
  };

  /** Screen pixels in one millimetre of floor, for the outline carried under the pointer. */
  const scaleAt = (x: number, y: number) => {
    const a = canvas.current?.floorAt(x, y), b = canvas.current?.floorAt(x - 1, y) ?? canvas.current?.floorAt(x + 1, y);
    return a && b && a[0] !== b[0] ? 1 / Math.abs(a[0] - b[0]) : null;
  };

  const pickCheck = (c: Check) => {
    setDraw(null);
    if (c.machine_id) return setWanted({ id: c.machine_id });
    const it = drawing.items.find((i) => i.id === c.item_ids[0]);
    select(it ? [it.id] : []);
    if (!it) return;
    const [x, y] = centre(it.footprint);
    if (x < view.x || x > view.x + view.w || y < view.y || y > view.y + view.h) setView({ ...view, x: x - view.w / 2, y: y - view.h / 2 });
  };

  // Enter and Space on a focused item. The other keys work on whatever is picked (./use-selection).
  const itemKey = (e: KeyboardEvent, id: string) => {
    if (!editable || (e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault();
    sel.toggle(e, id);
    if (e.key === "Enter" && !e.shiftKey && !sel.several) requestAnimationFrame(() => document.querySelector<HTMLButtonElement>("[data-picked] button")?.focus());
  };

  const tip = draw ? HINT[draw]
      : sel.several ? "Press items to add or take them away, or drag a box. Escape ends."
        : link || beltOf(drawing, item?.id ?? "") ? "A belt follows its machines. Drag a corner to choose its way."
        : selected.length ? "Drag to move; lines show when it lines up (Alt turns them off). Big enough on screen, it has squares to size it, a round dot to turn and orange dots to pull a belt; the bar does the same."
          : "Drag a box to pick several. Ctrl and the wheel, or two fingers, zoom; Space and drag looks around.";
  const busy = saving.busy || !!saving.theirs;
  const see3d = <ThreeDButton on={threeD} onToggle={() => setThreeD((v) => !v)} />;
  const moreButton = <Button className={TAP} aria-expanded={panel === "more"} onClick={() => setPanel((p) => (p === "more" ? null : "more"))}>More</Button>;
  const empty = editable && !drawing.items.length && !started && !draw;

  return (
    <div className="space-y-3">
      {!editable && (
        <p className="rounded-md border border-line bg-surface px-3 py-2 text-sm">
          {readOnly ? "You can look at this layout but not change it." : "Editing needs a tablet or a computer. You can view the layout here."}
        </p>
      )}
      {editable && (
        <TopBar canUndo={canUndo(h)} canRedo={canRedo(h)} onUndo={() => move(undo(historyRef.current))} onRedo={() => move(redo(historyRef.current))}
          status={saving.status} dirty={saving.save.kind === "unsaved" || saving.save.kind === "failed" || saving.save.kind === "saving"}
          saveDisabled={busy || saving.save.kind === "saving" || !saving.dirty()} onSave={saving.saveNow}
          more={panel === "more"} onMore={() => setPanel((p) => (p === "more" ? null : "more"))}
          publishDisabled={busy || !saving.unpublished || blocked} onPublish={() => setSheet({ kind: "publish", review: null })} threeD={see3d} />
      )}
      {saving.save.kind === "failed" && !isClash(saving.save.error) && <ErrorNotice error={saving.save.error} />}
      {saving.theirs && editable && (
        <div role="alert" data-testid="draft-clash" className="space-y-2 rounded-md border border-danger bg-danger-soft px-3 py-2 text-sm text-ink">
          <p>{clashText(saving.theirs)}</p>
          <p>Keep yours as a new draft (theirs stays in the history), or load theirs and lose your unsaved changes.</p>
          <div className="flex flex-wrap gap-2">
            <Button className={TAP} variant="primary" disabled={saving.busy} onClick={saving.keepMine}>Keep mine as a new draft</Button>
            <Button className={TAP} disabled={saving.busy} onClick={saving.loadTheirs}>Load theirs</Button>
          </div>
        </div>
      )}
      {saving.error != null && <ErrorNotice error={saving.error} />}
      {known.error != null && <ErrorNotice error={known.error} />}
      {saving.notice && <p role="status" className="rounded-md border border-line bg-success-soft px-3 py-2 text-sm text-ink">{saving.notice}</p>}
      {justPublished && published && !saving.unpublished && editable && (
        <div data-testid="published-by" className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink">
          <span>Published{published.published_by_name ? ` by ${published.published_by_name}` : ""}{published.published_at ? `, ${when(published.published_at)}` : ""}.</span>
          {before && mayPublish && <Button className={TAP} disabled={saving.busy} onClick={() => saving.goBack(before.version)}>Go back to version {before.version}</Button>}
        </div>
      )}
      {review && editable && (
        <div data-testid="review" className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-accent-soft px-3 py-2 text-sm text-ink">
          {review.status === "sent_back" ? (
            <span>{review.decided_by_name ?? "Someone"} sent version {review.version} back: “{review.reply}”</span>
          ) : (
            <>
              <span>
                {review.requested_by_name ?? "Someone"} sent version {review.version} to be published, {when(review.requested_at)}.
                {review.routed_to_names.length ? ` For ${review.routed_to_names.join(", ")}.` : ""}
              </span>
              <Button className={TAP} disabled={busy} onClick={() => setSheet({ kind: "publish", review })}>See the changes</Button>
            </>
          )}
        </div>
      )}
      <p aria-live="polite" aria-atomic="true" className="sr-only" data-testid="announce">{sel.said}</p>
      {sel.note && <p data-testid="note" className="rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink">{sel.note}</p>}
      <div className="flex flex-col gap-3 lg:flex-row">
        {editable && <Library missing={missing} total={machines.length} draw={draw} wanted={wanted} onPlace={place}
          sizes={sizes} shapes={known.shapes} areas={known.areas} unit={unit} scale={scaleAt} onPlaceAll={putAll}
          onCopy={() => setPanel((p) => (p === "copy" ? null : "copy"))}
          onDraw={(k) => { setDraw(k); select([]); }} />}
        {/* On a wide screen the 3D view stands beside the floor, else under it. */}
        <div className={threeD ? "grid min-w-0 flex-1 items-start gap-3 xl:grid-cols-2" : "min-w-0 flex-1"}>
        <div className="min-w-0 space-y-2">
          <Canvas ref={canvas} drawing={drawing} view={view} onView={setView} draw={editable ? draw : null}
            grid={editable ? grid : 0} cell={unit === "m" ? 1000 : 914.4} unit={unit} selected={selected} several={sel.several} flagged={flagged} shapes={known.shapes}
            editable={editable} newId={newId} docked={narrow && editable} onLive={threeD ? onLive : undefined}
            onSelect={select} onPull={pull}
            onCommit={(next, moved) => { apply(() => (moved?.length === 1 ? joinAt(next, moved[0], newId) : next)); setDraw(null); }} onKey={itemKey} underlay={plan.underlay}
            bar={editable && selected.length > 0 && !draw && (
              <PickedBar key={selected.join()} drawing={drawing} apply={apply} items={chosen} link={link} machines={machines} unit={unit} docked={narrow}
                known={item?.machine_id ? sizes.get(item.machine_id) : undefined}
                onTurn={() => sel.turn()} onCopy={sel.copy} onDuplicate={sel.duplicate} onRemove={sel.remove}
                onBelt={(to) => pull(item!.id, to)} onNumbers={() => setPanel("numbers")} />
            )}>
            {empty && <EmptyFloor lineId={lineId} onImport={onImport}
              onDrag={() => { setStarted(true); if (missing[0]) setWanted({ id: missing[0].id }); }} />}
          </Canvas>
          {unsure.length > 0 && (editable
            ? <Button className={TAP} data-testid="guess-count" onClick={nextGuess}>{guessText(unsure.length)}</Button>
            : <p data-testid="guess-count" className="text-sm text-ink">{guessText(unsure.length)}</p>)}
          {editable && <p className="text-xs text-ink-muted">{tip}</p>}
          <ZoomBar onZoom={(k) => setView((v) => zoomAt(v, [v.x + v.w / 2, v.y + v.h / 2], k))} onFit={() => setView(fitView(drawing))}>
            <span className="text-xs text-ink-muted">
              Floor {formatLength(drawing.width_mm, unit)} by {formatLength(drawing.depth_mm, unit)}
              {item && !beltOf(drawing, item.id) ? ` · ${itemName(item)} is ${formatLength(bounds(item.footprint).w, unit)} by ${formatLength(bounds(item.footprint).d, unit)}` : ""}
            </span>
            {editable && <Button className={TAP} aria-pressed={sel.several} variant={sel.several ? "primary" : "secondary"} onClick={() => sel.setSeveral(!sel.several)}>Pick several</Button>}
            {editable && sel.canPaste && <Button className={TAP} onClick={sel.paste}>Paste</Button>}
            <FloorPlanSwitch plan={plan} />
            {!editable && <>{see3d}{!small && moreButton}</>}
          </ZoomBar>
          {editable && (
            <Offers drawing={drawing} offers={offers} joins={joins}
              onAttach={(some) => apply((d) => attachBelts(d, some, newId))}
              onJoin={(j) => { const left = joins.filter((x) => x !== j); apply((d) => addBelt(d, j.from, j.to, newId)); setJoins(left); }} />
          )}
          {editable && <Checks checks={checks} ready={drawing.items.some((i) => i.kind === "machine")} onPick={pickCheck} />}
        </div>
        {threeD && (
          <Draft3D lineId={lineId} drawing={drawing} machines={machines} shapes={known.shapes} selected={selected} liveRef={live}
            onSelect={(id) => select([id])} onClose={() => setThreeD(false)} />
        )}
        </div>
        {panel === "numbers" && editable && item && (
          <SidePanel title={`Numbers: ${itemName(item)}`} onClose={() => setPanel(null)}>
            <p className="text-xs text-ink-muted">In millimetres.</p>
            <NumbersPanel key={item.id} item={item} machines={machines} apply={apply} />
          </SidePanel>
        )}
        {panel === "copy" && editable && (
          <SidePanel title="Copy from another line" onClose={() => setPanel(null)}>
            <CopyLine lineId={lineId} current={drawing} onUse={(next) => { apply(() => next); setView(fitView(next)); select([]); setPanel(null); }} />
          </SidePanel>
        )}
        {panel === "more" && !small && (
          <SidePanel title="More" onClose={() => setPanel(null)}>
            {editable && <FloorSettings drawing={drawing} apply={apply} unit={unit} snapStep={snapStep} onSnapStep={setSnapStep} />}
            {editable && <Button className={`w-full ${TAP}`} disabled={!item} onClick={() => setPanel("numbers")}>
              {item ? `All numbers of ${itemName(item)}` : "All numbers: pick something first"}
            </Button>}
            <Versions versions={saving.versions} open={saving.opened?.version ?? null} onRestore={saving.restore} busy={busy} editable={editable}
              onName={saving.name} onCompare={(from, to) => setSheet({ kind: "compare", from, to })} onPrint={(v) => void print(v)} />
          </SidePanel>
        )}
      </div>
      {sheet?.kind === "publish" && (
        <PublishDialog lineId={lineId} unit={unit} approved={known.areas} review={sheet.review}
          prepare={async () => {
            if (!sheet.review) return saving.prepare();
            const got = await getVersion(lineId, sheet.review.version);
            return { version: sheet.review.version, drawing: drawingFrom(got.layout), issues: got.issues };
          }}
          onPublish={(version) => { setSheet(null); setJustPublished(true); void saving.publish(version); }}
          onSent={(next, message) => { setSheet(null); setReview(next); saving.say(message); }}
          onClose={() => setSheet(null)} />
      )}
      {sheet?.kind === "compare" && (
        <CompareView lineId={lineId} versions={saving.versions} from={sheet.from} to={sheet.to} unit={unit} approved={known.areas} onClose={() => setSheet(null)} />
      )}
      {sheet?.kind === "print" && (
        <PrintView drawing={sheet.drawing} title={`${lineName}, layout version ${sheet.version}`} draft={sheet.draft} unit={unit} onClose={() => setSheet(null)} />
      )}
    </div>
  );
}
