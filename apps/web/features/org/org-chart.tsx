"use client";
/** The org as a top-down chart (brief 247): boxes joined by right-angle lines, pan and zoom, collapse, search, drag to move,
 *  Alt-drop for a dotted line. Every drag has a keyboard way ("Move to…", "Add dotted line…" in the box menu).
 *  The server decides who is in `view` and re-checks every write; the loop rule is 223's. */
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, cx, Input } from "@/components/ui/primitives";
import { Dialog, Notice } from "@/features/tenants/settings-ui";
import { addDottedLine, getMovePlan, movePosition, removeDottedLine, undoMove } from "./api";
import { ChartPicker, type PickOption } from "./chart-picker";
import {
  BOX_H, BOX_W, chainOf, deptHue, dropVerdict, layoutChart, movePlan, planView, POSITION_PREFIX, positionTarget,
  searchPositions, subtreeCounts, undoOpen, type PlanView,
} from "./chart-logic";
import { personName } from "./logic";
import type { OrgView, PositionView } from "./types";

type Tf = { x: number; y: number; k: number };
type Picker = { mode: "move" | "dotted"; id: string };
type Undo = { id: string; from: string | null; at: number };
const MIN_K = 0.15, MAX_K = 2, LONG_PRESS_MS = 450, BIG = 150;
const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));
const seatName = (p: PositionView | undefined) => (p ? (p.user_id ? personName(p) : `${p.title} (vacant)`) : "the top");

type Props = {
  view: OrgView; canEdit: boolean; onChanged: () => void;
  /** Open a person's editor. Left out where the chart is read-only (Me > My team, department pages). */
  onOpen?: (p: PositionView) => void;
};

export function OrgChart({ view, canEdit, onChanged, onOpen }: Props) {
  const positions = view.positions;
  const byId = useMemo(() => new Map(positions.map((p) => [p.id, p])), [positions]);
  const dept = useMemo(() => new Map(view.departments.map((d) => [d.id, d])), [view.departments]);
  const counts = useMemo(() => subtreeCounts(positions), [positions]);
  const [closed, setClosed] = useState<Set<string>>(() => {
    if (positions.length <= BIG) return new Set();
    const depth = (p: PositionView) => chainOf(positions, p.id).length;                // a big org opens two levels deep
    return new Set(positions.filter((p) => depth(p) >= 2 && (counts.get(p.id) ?? 0) > 0).map((p) => p.id));
  });
  const layout = useMemo(() => layoutChart(positions, closed), [positions, closed]);

  const box = useRef<HTMLDivElement>(null);
  const [tf, setTf] = useState<Tf>({ x: 16, y: 16, k: 1 });
  const [selected, setSelected] = useState<string | null>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [fly, setFly] = useState<string | null>(null);
  const [menu, setMenu] = useState<string | null>(null);
  const [picker, setPicker] = useState<Picker | null>(null);
  const [confirm, setConfirm] = useState<{ id: string; to: string | null; plan: PlanView } | null>(null);
  const [dragged, setDragged] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [undo, setUndo] = useState<Undo | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [fail, setFail] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());

  const chain = useMemo(() => (selected ? chainOf(positions, selected) : []), [positions, selected]);
  const onChain = useMemo(() => new Set(chain.map((p) => p.id)), [chain]);
  const hits = useMemo(() => searchPositions(positions, view.departments, query).slice(0, 8), [positions, view.departments, query]);

  // arrow-key neighbours, from what is on screen
  const nav = useMemo(() => {
    const kids = new Map<string | null, string[]>();
    for (const [id] of layout.nodes) {
      const up = byId.get(id)?.reports_to_position_id;
      const key = up && layout.nodes.has(up) ? up : null;
      kids.set(key, [...(kids.get(key) ?? []), id]);
    }
    for (const list of kids.values()) {
      list.sort((a, b) => {
        const A = layout.nodes.get(a)!, B = layout.nodes.get(b)!;
        return A.y - B.y || A.x - B.x;
      });
    }
    return kids;
  }, [layout, byId]);
  const firstId = nav.get(null)?.[0] ?? null;
  const tabStop = focusId && layout.nodes.has(focusId) ? focusId : firstId;

  const fit = () => {
    const el = box.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const k = clamp(Math.min((r.width - 32) / layout.width, (r.height - 32) / layout.height), MIN_K, 1);
    setTf({ k, x: (r.width - layout.width * k) / 2, y: 16 });
  };
  const fitted = useRef(false);
  useLayoutEffect(() => { if (!fitted.current && box.current) { fitted.current = true; fit(); } });

  const zoomAt = (factor: number, cx: number, cy: number) => setTf((t) => {
    const k = clamp(t.k * factor, MIN_K, MAX_K);
    return { k, x: cx - (cx - t.x) * (k / t.k), y: cy - (cy - t.y) * (k / t.k) };
  });
  const zoomMiddle = (factor: number) => {
    const r = box.current?.getBoundingClientRect();
    if (r) zoomAt(factor, r.width / 2, r.height / 2);
  };

  // wheel and trackpad pinch (ctrl + wheel) zoom around the pointer; this needs a non-passive listener
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      zoomAt(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)), e.clientX - r.left, e.clientY - r.top);
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, []);

  // fly to a person once their box exists (their branch may have been collapsed)
  useEffect(() => {
    if (!fly) return;
    const b = layout.nodes.get(fly), r = box.current?.getBoundingClientRect();
    if (!b || !r) return;
    setTf((t) => {
      const k = clamp(Math.max(t.k, 0.9), MIN_K, MAX_K);
      return { k, x: r.width / 2 - (b.x + b.w / 2) * k, y: r.height / 2 - (b.y + b.h / 2) * k };
    });
    setFocusId(fly);
    setFly(null);
    requestAnimationFrame(() => box.current?.querySelector<HTMLElement>(`[data-position="${CSS.escape(fly)}"]`)?.focus({ preventScroll: true }));
  }, [fly, layout]);

  const flyTo = (id: string) => {
    const open = chainOf(positions, id).slice(0, -1).map((p) => p.id);
    setClosed((c) => (open.some((x) => c.has(x)) ? new Set([...c].filter((x) => !open.includes(x))) : c));
    setSelected(id);
    setFly(id);
  };

  // ---- pan, pinch and long-press (pointer events) -------------------------------------------------------------------
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const pinch = useRef<number | null>(null);
  const press = useRef<{ id: string; timer: number; x: number; y: number } | null>(null);
  const touchDrag = useRef<string | null>(null);
  const boxAt = (x: number, y: number) => document.elementFromPoint(x, y)?.closest<HTMLElement>("[data-chart-box]")?.dataset.position ?? null;

  const cancelPress = () => { if (press.current) window.clearTimeout(press.current.timer); press.current = null; };
  const onPointerDown = (e: React.PointerEvent) => {
    const hit = (e.target as HTMLElement).closest<HTMLElement>("[data-chart-box]");
    if ((e.target as HTMLElement).closest("button,input,[role=menu]")) return;
    if (e.pointerType === "mouse" && hit) return;                                 // a mouse drags the box itself
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (e.pointerType === "mouse") e.currentTarget.setPointerCapture(e.pointerId);
    if (e.pointerType === "touch" && hit && canEdit && pointers.current.size === 1) {
      const id = hit.dataset.position as string;
      press.current = {
        id, x: e.clientX, y: e.clientY,
        timer: window.setTimeout(() => { touchDrag.current = id; setDragged(id); press.current = null; navigator.vibrate?.(20); }, LONG_PRESS_MS),
      };
    }
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const last = pointers.current.get(e.pointerId);
    if (touchDrag.current) { setOver(boxAt(e.clientX, e.clientY)); return; }
    if (!last) return;
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (press.current && Math.hypot(e.clientX - press.current.x, e.clientY - press.current.y) > 8) cancelPress();
    if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y), r = box.current?.getBoundingClientRect();
      if (pinch.current && r && d > 0) zoomAt(d / pinch.current, (a.x + b.x) / 2 - r.left, (a.y + b.y) / 2 - r.top);
      pinch.current = d;
      return;
    }
    if (pointers.current.size === 1 && !press.current) {
      const dx = e.clientX - last.x, dy = e.clientY - last.y;
      setTf((t) => ({ ...t, x: t.x + dx, y: t.y + dy }));
    }
  };
  const onPointerUp = (e: React.PointerEvent) => {
    cancelPress();
    pointers.current.delete(e.pointerId);
    pinch.current = null;
    if (touchDrag.current) {
      const id = touchDrag.current, to = boxAt(e.clientX, e.clientY);
      touchDrag.current = null;
      setDragged(null); setOver(null);
      if (to) void drop(id, to, false);
    }
  };

  // ---- moving and linking ---------------------------------------------------------------------------------------
  async function guard(work: () => Promise<void>) {
    setBusy(true); setFail(null);
    try { await work(); } catch (e) { setFail(e); } finally { setBusy(false); }
  }

  async function drop(id: string, to: string | null, alt: boolean) {
    setNote(null); setFail(null);
    if (alt) {
      if (!to || to === id) { setFail("Drop on another person to add a dotted line."); return; }
      await guard(async () => {
        await addDottedLine(id, positionTarget(to), seatName(byId.get(to)));
        setNote(`Dotted line added: ${seatName(byId.get(id))} to ${seatName(byId.get(to))}.`);
        onChanged();
      });
      return;
    }
    const verdict = dropVerdict(positions, id, to);
    if (!verdict.ok) { setFail(verdict.reason); return; }
    await guard(async () => {
      let plan: PlanView;
      try { plan = await getMovePlan(id, to); } catch { plan = planView(movePlan(positions, id, to)); }
      if (!plan.ok) { setFail(plan.reason ?? "That move is not allowed."); return; }
      setConfirm({ id, to, plan });
    });
  }

  async function doMove() {
    if (!confirm) return;
    const { id, to, plan } = confirm;
    const from = byId.get(id)?.reports_to_position_id ?? null;
    setConfirm(null);
    await guard(async () => {
      await movePosition(id, to);
      setUndo({ id, from, at: Date.now() });
      setNow(Date.now());
      setNote(`Moved. ${plan.sentence}`);
      onChanged();
    });
  }

  async function doUndo() {
    if (!undo) return;
    const u = undo;
    setUndo(null);
    await guard(async () => {
      await undoMove(u.id, u.from);
      setNote("Move undone.");
      onChanged();
    });
  }

  async function unlink(id: string, kind: string, targetId: string, label: string) {
    setMenu(null);
    await guard(async () => {
      await removeDottedLine(id, kind, targetId);
      setNote(`Dotted line removed: ${label}.`);
      onChanged();
    });
  }

  useEffect(() => {
    if (!undo) return;
    const t = window.setInterval(() => setNow(Date.now()), 15_000);
    return () => window.clearInterval(t);
  }, [undo]);
  const undoable = undo && undoOpen(undo.at, now) ? undo : null;

  // ---- keyboard ---------------------------------------------------------------------------------------------------
  const onKey = (e: React.KeyboardEvent, p: PositionView) => {
    if ((e.target as HTMLElement).closest("button,input")) return;
    const parent = p.reports_to_position_id && layout.nodes.has(p.reports_to_position_id) ? p.reports_to_position_id : null;
    const sibs = nav.get(parent) ?? [];
    const at = sibs.indexOf(p.id);
    let next: string | null | undefined;
    if (e.key === "ArrowUp") next = parent;
    else if (e.key === "ArrowDown") next = nav.get(p.id)?.[0];
    else if (e.key === "ArrowLeft") next = sibs[at - 1];
    else if (e.key === "ArrowRight") next = sibs[at + 1];
    else if (e.key === "Enter") { e.preventDefault(); onOpen?.(p); return; }
    else if (e.key === " ") { e.preventDefault(); setSelected(p.id); return; }
    else if (e.key === "ContextMenu" || (e.key === "F10" && e.shiftKey)) { e.preventDefault(); setMenu(p.id); return; }
    else return;
    e.preventDefault();
    if (next) {
      setFocusId(next);
      setSelected(next);
      box.current?.querySelector<HTMLElement>(`[data-position="${CSS.escape(next)}"]`)?.focus();
    }
  };

  // ---- pickers ----------------------------------------------------------------------------------------------------
  const pickerOptions = (pk: Picker): PickOption[] => {
    const here = byId.get(pk.id);
    const people = positions.filter((p) => p.id !== pk.id).map<PickOption>((p) => {
      const d = p.department_id ? dept.get(p.department_id)?.name : undefined;
      const hint = [p.title, d].filter(Boolean).join(" · ");
      if (pk.mode === "move") {
        const v = dropVerdict(positions, pk.id, p.id);
        return { id: p.id, name: seatName(p), hint, disabled: v.ok ? undefined : v.reason };
      }
      const already = here?.dotted_lines.some((l) => l.target_id === `${POSITION_PREFIX}${p.id}`);
      return { id: `${POSITION_PREFIX}${p.id}`, name: seatName(p), hint, disabled: already ? "Already has a dotted line here." : undefined };
    });
    if (pk.mode === "move") {
      const top = dropVerdict(positions, pk.id, null);
      return [{ id: "__top", name: "Top of the chart", hint: "Reports to no one", disabled: top.ok ? undefined : top.reason }, ...people];
    }
    const t = view.targets;
    return [
      ...people,
      ...t.lines.map((l) => ({ id: `line:${l.id}`, name: l.name, hint: "Line" })),
      ...t.projects.map((x) => ({ id: `project:${x.id}`, name: x.name, hint: "Project" })),
    ];
  };

  async function picked(pk: Picker, o: PickOption) {
    setPicker(null);
    if (pk.mode === "move") { await drop(pk.id, o.id === "__top" ? null : o.id, false); return; }
    const ref = o.id.startsWith(POSITION_PREFIX) ? { kind: "area", target_id: o.id }
      : o.id.startsWith("line:") ? { kind: "line", target_id: o.id.slice(5) }
      : o.id.startsWith("project:") ? { kind: "project", target_id: o.id.slice(8) }
      : { kind: "area", target_id: o.id.replace(/^area:/, "") };
    setNote(null);
    await guard(async () => {
      await addDottedLine(pk.id, ref, o.name);
      setNote(`Dotted line added: ${seatName(byId.get(pk.id))} to ${o.name}.`);
      onChanged();
    });
  }

  // ---- drawing ----------------------------------------------------------------------------------------------------
  const links = useMemo(() => {
    const out: { key: string; from: string; to: string; label: string }[] = [];
    for (const p of positions) {
      for (const l of p.dotted_lines) {
        if (!l.target_id.startsWith(POSITION_PREFIX)) continue;
        const to = l.target_id.slice(POSITION_PREFIX.length);
        if (layout.nodes.has(p.id) && layout.nodes.has(to)) out.push({ key: `${p.id}>${to}`, from: p.id, to, label: l.label });
      }
    }
    return out;
  }, [positions, layout]);

  const dottedPath = (a: string, b: string) => {
    const A = layout.nodes.get(a)!, B = layout.nodes.get(b)!;
    const right = B.x + B.w / 2 >= A.x + A.w / 2;
    const sx = right ? A.x + A.w : A.x, tx = right ? B.x : B.x + B.w, sy = A.y + A.h / 2, ty = B.y + B.h / 2;
    const d = Math.max(60, Math.abs(tx - sx) / 2) * (right ? 1 : -1);
    return { path: `M ${sx} ${sy} C ${sx + d} ${sy}, ${tx - d} ${ty}, ${tx} ${ty}`, mx: (sx + tx) / 2, my: (sy + ty) / 2 };
  };

  const hover = dragged && over && over !== dragged ? { plan: planView(movePlan(positions, dragged, over)), to: over } : null;
  const menuBox = menu ? layout.nodes.get(menu) : undefined;
  const menuSeat = menu ? byId.get(menu) : undefined;
  const toggle = (id: string) => setClosed((c) => { const n = new Set(c); if (!n.delete(id)) n.add(id); return n; });
  const parents = positions.filter((p) => (counts.get(p.id) ?? 0) > 0).map((p) => p.id);

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-start gap-2">
        <div className="relative min-w-0 flex-1 basis-60">
          <Input aria-label="Find a person" role="combobox" aria-expanded={hits.length > 0} aria-controls="chart-hits" value={query}
            placeholder="Find a person, title or department" onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && hits[0]) { flyTo(hits[0].id); setQuery(""); }
              if (e.key === "Escape") setQuery("");
            }} />
          {hits.length > 0 && (
            <ul id="chart-hits" role="listbox" aria-label="Matches"
              className="absolute z-20 mt-1 max-h-72 w-full overflow-y-auto rounded-md border border-line bg-surface shadow-pop">
              {hits.map((p) => (
                <li key={p.id} role="option" aria-selected={false}>
                  <button type="button" onClick={() => { flyTo(p.id); setQuery(""); }}
                    className="flex min-h-10 w-full flex-col px-3 py-1.5 text-left hover:bg-accent-soft">
                    <span className="text-sm font-medium text-ink">{seatName(p)}</span>
                    <span className="text-xs text-ink-muted">{p.title}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="flex flex-wrap gap-1" role="group" aria-label="Chart view">
          <Button size="sm" onClick={fit}>Fit to screen</Button>
          <Button size="sm" aria-label="Zoom in" onClick={() => zoomMiddle(1.25)}>+</Button>
          <Button size="sm" aria-label="Zoom out" onClick={() => zoomMiddle(0.8)}>−</Button>
          <Button size="sm" onClick={() => { setClosed(new Set()); }}>Expand all</Button>
          <Button size="sm" onClick={() => setClosed(new Set(parents))}>Collapse all</Button>
        </div>
      </div>

      {chain.length > 0 && (
        <nav aria-label="Chain up to the top" className="flex flex-wrap items-center gap-1 text-xs text-ink-muted">
          {chain.map((p, i) => (
            <span key={p.id} className="flex items-center gap-1">
              {i > 0 && <span aria-hidden>›</span>}
              <button type="button" onClick={() => flyTo(p.id)} aria-current={i === chain.length - 1 ? "true" : undefined}
                className={cx("min-h-7 rounded px-1 hover:bg-accent-soft", i === chain.length - 1 && "font-semibold text-ink")}>{seatName(p)}</button>
            </span>
          ))}
        </nav>
      )}

      {note && <Notice tone="success" role="status">{note}{undoable && <> <Button size="sm" variant="secondary" onClick={doUndo}>Undo</Button> <span className="text-xs">for 10 minutes</span></>}</Notice>}
      {fail != null && <ErrorNotice error={fail} />}

      <div ref={box} data-testid="org-chart" onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp} onClick={(e) => { if (!(e.target as HTMLElement).closest("[data-chart-box],[role=menu]")) { setMenu(null); setSelected(null); } }}
        className={cx("relative h-[68vh] min-h-[420px] touch-none select-none overflow-hidden rounded-md border border-line bg-surface-sunken", dragged && "cursor-grabbing")}>
        <div className="absolute left-0 top-0 origin-top-left" style={{ width: layout.width, height: layout.height, transform: `translate(${tf.x}px, ${tf.y}px) scale(${tf.k})` }}>
          <svg width={layout.width} height={layout.height} className="pointer-events-none absolute left-0 top-0 overflow-visible" aria-hidden>
            {layout.edges.map((e) => (
              <path key={e.to} d={e.path} fill="none" strokeLinejoin="round"
                className={onChain.has(e.from) && onChain.has(e.to) ? "stroke-accent" : "stroke-line-strong"}
                strokeWidth={onChain.has(e.from) && onChain.has(e.to) ? 3 : 1.5} />
            ))}
            {links.map((l) => <path key={l.key} d={dottedPath(l.from, l.to).path} fill="none" strokeDasharray="6 5" strokeWidth={1.75} className="stroke-ink-muted" data-dotted={l.key} />)}
          </svg>
          {links.map((l) => {
            const m = dottedPath(l.from, l.to);
            return (
              <span key={l.key} style={{ left: m.mx, top: m.my }}
                className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-1/2 whitespace-nowrap rounded bg-surface px-1.5 text-[11px] text-ink-muted ring-1 ring-line">
                Dotted: {l.label}
              </span>
            );
          })}
          <div role="tree" aria-label="Org chart boxes" aria-multiselectable={false}>
            {[...layout.nodes].map(([id, b]) => {
              const p = byId.get(id) as PositionView;
              const d = p.department_id ? dept.get(p.department_id) : undefined;
              const kids = counts.get(id) ?? 0;
              const shut = closed.has(id);
              const loose = p.dotted_lines.filter((l) => !l.target_id.startsWith(POSITION_PREFIX));
              const stop = tabStop === id;
              const target = hover?.to === id;
              return (
                <div key={id} role="treeitem" data-chart-box data-position={id} aria-level={chainOf(positions, id).length}
                  aria-selected={selected === id} aria-expanded={kids ? !shut : undefined}
                  aria-label={[seatName(p), p.title, d && !d.hidden ? d.name : "", loose.length ? `Dotted: ${loose.map((l) => l.label).join(", ")}` : "", kids > 0 ? String(kids) : ""].filter(Boolean).join(" ")}
                  tabIndex={stop ? 0 : -1} draggable={canEdit} onKeyDown={(e) => onKey(e, p)}
                  onFocus={() => setFocusId(id)} onClick={() => setSelected(id)} onDoubleClick={() => onOpen?.(p)}
                  onDragStart={(e) => { e.dataTransfer.setData("text/plain", id); e.dataTransfer.effectAllowed = "copyMove"; setDragged(id); }}
                  onDragEnd={() => { setDragged(null); setOver(null); }}
                  onDragOver={(e) => { if (!dragged) return; e.preventDefault(); e.dataTransfer.dropEffect = e.altKey ? "copy" : "move"; setOver(id); }}
                  onDragLeave={() => setOver((o) => (o === id ? null : o))}
                  onDrop={(e) => { e.preventDefault(); const from = dragged; setDragged(null); setOver(null); if (from) void drop(from, id, e.altKey); }}
                  style={{ left: b.x, top: b.y, width: BOX_W, height: BOX_H, borderLeftColor: `hsl(${deptHue(d?.key)} 60% 45%)` }}
                  className={cx("absolute flex flex-col justify-center overflow-hidden rounded-lg border border-l-[6px] bg-surface px-2.5 py-1 text-left shadow-sm outline-none focus-visible:ring-2 focus-visible:ring-accent",
                    selected === id || onChain.has(id) ? "border-accent" : "border-line", target && (hover?.plan.ok ? "bg-accent-soft ring-2 ring-accent" : "ring-2 ring-danger"),
                    dragged === id && "opacity-50", canEdit && "cursor-grab")}>
                  <span className={cx("truncate pr-12 text-sm font-semibold", p.user_id ? "text-ink" : "text-danger")}>{seatName(p)}</span>{" "}
                  <span className="truncate text-xs text-ink-muted">{p.title}</span>{" "}
                  <span className="mt-0.5 flex items-center gap-1 text-[11px] text-ink-muted">
                    {d && !d.hidden && (
                      <span className="inline-flex max-w-[9rem] items-center gap-1 truncate rounded-full px-1.5 py-px text-[10px] font-medium"
                        style={{ background: `hsl(${deptHue(d.key)} 70% 94%)`, color: `hsl(${deptHue(d.key)} 60% 28%)` }}>
                        <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: `hsl(${deptHue(d.key)} 60% 45%)` }} />
                        <span className="truncate">{d.name}</span>
                      </span>
                    )}
                    {" "}
                    {loose.length > 0 && <span className="truncate" title={loose.map((l) => l.label).join(", ")}>Dotted: {loose.map((l) => l.label).join(", ")}</span>}
                  </span>
                  <span className="absolute right-1 top-1 flex items-center gap-0.5">
                    {kids > 0 && (
                      <button type="button" tabIndex={stop ? 0 : -1} aria-label={`${shut ? "Show" : "Hide"} ${kids} under ${seatName(p)}`} aria-expanded={!shut}
                        onClick={(e) => { e.stopPropagation(); toggle(id); }} className="min-h-6 rounded px-1 text-[11px] text-ink-muted hover:bg-accent-soft">
                        {shut ? "▸" : "▾"} {kids}
                      </button>
                    )}
                    <button type="button" tabIndex={stop ? 0 : -1} aria-label={`Actions for ${seatName(p)}`} aria-haspopup="menu" aria-expanded={menu === id}
                      onClick={(e) => { e.stopPropagation(); setSelected(id); setMenu(menu === id ? null : id); }}
                      className="min-h-6 rounded px-1 text-ink-muted hover:bg-accent-soft"><svg aria-hidden viewBox="0 0 16 16" className="size-4" fill="currentColor"><circle cx="3" cy="8" r="1.4" /><circle cx="8" cy="8" r="1.4" /><circle cx="13" cy="8" r="1.4" /></svg></button>
                  </span>
                </div>
              );
            })}
          </div>
        </div>

        {menu && menuBox && menuSeat && (
          <div role="menu" aria-label={`Actions for ${seatName(menuSeat)}`} style={{ left: tf.x + menuBox.x * tf.k, top: tf.y + (menuBox.y + BOX_H) * tf.k + 4 }}
            onKeyDown={(e) => { if (e.key === "Escape") setMenu(null); }}
            className="absolute z-30 min-w-52 space-y-0.5 rounded-md border border-line bg-surface p-1 text-sm shadow-pop">
            {onOpen && <MenuItem onClick={() => { setMenu(null); onOpen(menuSeat); }}>Open</MenuItem>}
            {canEdit && <MenuItem onClick={() => { setMenu(null); setPicker({ mode: "move", id: menu }); }}>Move to…</MenuItem>}
            {canEdit && <MenuItem onClick={() => { setMenu(null); setPicker({ mode: "dotted", id: menu }); }}>Add dotted line…</MenuItem>}
            {canEdit && menuSeat.dotted_lines.map((l) => (
              <MenuItem key={`${l.kind}:${l.target_id}`} onClick={() => void unlink(menuSeat.id, l.kind, l.target_id, l.label)}>Remove dotted line: {l.label}</MenuItem>
            ))}
            {!onOpen && !canEdit && <p className="px-2 py-1 text-xs text-ink-muted">You can look, not change.</p>}
          </div>
        )}

        {dragged && (
          <div role="status" className="pointer-events-none absolute inset-x-2 top-2 z-20 rounded-md border border-line bg-surface px-3 py-1.5 text-xs shadow-pop">
            {hover
              ? hover.plan.ok ? <>Drop on {seatName(byId.get(hover.to))}: new chain {hover.plan.chain.map((c) => c.name).join(" › ")}.</>
                : <span className="text-danger">Cannot drop here: {hover.plan.reason}</span>
              : <>Drag onto a manager to move {seatName(byId.get(dragged))}{(counts.get(dragged) ?? 0) > 0 ? " and their branch" : ""}. Hold Alt to add a dotted line instead.</>}
          </div>
        )}
        {busy && <span className="sr-only" role="status">Working</span>}
      </div>
      <p className="text-xs text-ink-muted">
        {canEdit ? "Drag a box onto a manager to move them and their branch. Alt-drop adds a dotted line. Arrow keys move around; the ⋯ menu has Move to… and Add dotted line…. " : "Arrow keys move around the chart. "}
        Scroll or pinch to zoom, drag the background to pan.
      </p>

      {confirm && (
        <Dialog open onClose={() => setConfirm(null)} title="Move this branch?" description={confirm.plan.sentence}
          footer={<><Button variant="secondary" onClick={() => setConfirm(null)}>Cancel</Button><Button onClick={doMove}>Move</Button></>}>
          <p className="text-xs font-medium text-ink">Who moves</p>
          <ul aria-label="Who moves" className="max-h-40 list-disc space-y-0.5 overflow-y-auto pl-5 text-sm text-ink">
            {confirm.plan.moving.map((m) => <li key={m.id}>{m.name}</li>)}
          </ul>
          <p className="mt-2 text-xs font-medium text-ink">New chain</p>
          <p className="text-sm text-ink-muted">{confirm.plan.chain.length ? confirm.plan.chain.map((c) => c.name).join(" › ") : "Top of the chart"}</p>
          <p className="mt-2 text-xs text-ink-muted">It is recorded in the audit trail, and you can undo it for 10 minutes.</p>
        </Dialog>
      )}
      {picker && (
        <ChartPicker title={picker.mode === "move" ? `Move ${seatName(byId.get(picker.id))} to…` : `Add a dotted line for ${seatName(byId.get(picker.id))}`}
          description={picker.mode === "move" ? "Pick the manager they will report to. Their branch moves with them." : "Pick a manager, a line or a project. Or type an area name."}
          options={pickerOptions(picker)} onClose={() => setPicker(null)} onPick={(o) => void picked(picker, o)}
          custom={picker.mode === "dotted" ? (typed) => ({ id: `area:${typed}`, name: typed, hint: "Area (typed)" }) : undefined} />
      )}
    </div>
  );
}

function MenuItem({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return <button type="button" role="menuitem" onClick={onClick} className="block min-h-9 w-full rounded px-2 text-left text-ink hover:bg-accent-soft">{children}</button>;
}
