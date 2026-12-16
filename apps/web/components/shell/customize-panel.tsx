"use client";
/**
 * Brief 221: "Customize sidebar". Pin, unpin, reorder (drag, or Move up / Move down), rename and group your pages;
 * owners and admins also set their plant's default per role and lock up to three pages for everyone.
 * On a phone it fills the screen.
 */
import { useEffect, useState } from "react";
import { Dialog } from "@/components/ui/dialog";
import { Button, cx, Input, Select } from "@/components/ui/primitives";
import { listPlants } from "@/features/plants/api";
import { ROLE_LABEL, ROLES, type Role } from "@/features/roles";
import { getPlantSidebar, savePlantSidebar, type PlantSidebar } from "@/features/sidebar-prefs/api";
import {
  addGroup, allowed, forEveryone, MAX_GROUPS, MAX_LABEL, MAX_LOCKS, MAX_PINS, movePin, pinPage, removeGroup, renameGroup, renamePin,
  setGroup, toggleLock, unpinPage, type ResolvedPin,
} from "@/features/sidebar-prefs/logic";
import { canonicalKey, PAGES, pageByKey } from "@/features/sidebar-prefs/pages";
import { useSidebar } from "@/features/sidebar-prefs/provider";
import type { Plant } from "@/lib/types";
import { Icon } from "./icons";

const TOUCH = "min-h-11 md:min-h-0";
const SQUARE = "min-h-11 min-w-11 md:min-h-0 md:min-w-0";
const H = "text-sm font-semibold text-ink";

export const hiddenNote = (n: number) => `${n} pinned ${n === 1 ? "page is" : "pages are"} hidden: your role can't open ${n === 1 ? "it" : "them"}.`;
export const overflowNote = (n: number) => `${n} pinned ${n === 1 ? "page is" : "pages are"} not shown: only ${MAX_PINS} fit.`;

export function CustomizePanel() {
  const { panelOpen, setPanelOpen, view, sample, error, save, ready } = useSidebar();
  return (
    <Dialog open={panelOpen} onOpenChange={setPanelOpen} title="Customize sidebar"
      description={`Pin up to ${MAX_PINS} pages to the top. The sections below stay as they are.`}
      className="max-md:!inset-0 max-md:!max-h-none max-md:!w-full max-md:!max-w-none max-md:!translate-x-0 max-md:!translate-y-0 max-md:!rounded-none">
      {panelOpen && (
        <div className="space-y-5" data-customize>
          {sample && <p className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink-muted">Sample: saved in this browser only.</p>}
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
          {!ready ? <p className="text-sm text-ink-muted">Loading your sidebar…</p> : (
            <>
              <Pinned />
              <AddPages />
              <Headings />
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
                <Button type="button" className={TOUCH} onClick={() => save(null)}>Reset to my role&apos;s default</Button>
                <Button type="button" variant="primary" className={TOUCH} onClick={() => setPanelOpen(false)}>Done</Button>
              </div>
              <PlantDefaults pins={view.pins} />
            </>
          )}
        </div>
      )}
    </Dialog>
  );
}

function Pinned() {
  const { view, ctx, save } = useSidebar();
  const [drag, setDrag] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const move = (pin: ResolvedPin, target: ResolvedPin, at: number, from?: HTMLButtonElement) => {
    save(movePin(view.saved, pin.key, target.key));
    // Reordering moves the row, which drops keyboard focus: put it back (on the row's other button at either end).
    if (from) requestAnimationFrame(() => (from.disabled ? from.closest("li")?.querySelector<HTMLButtonElement>("button:not(:disabled)") : from)?.focus());
    setSaid(`${pin.label} moved to position ${at + 1} of ${view.pins.length}`);
  };
  return (
    <section aria-label="Pinned pages" className="space-y-2">
      <h3 className={H}>Pinned ({view.pins.length} of {MAX_PINS})</h3>
      {view.hidden > 0 && <p className="text-sm text-ink-muted">{hiddenNote(view.hidden)}</p>}
      {view.overflow > 0 && <p className="text-sm text-ink-muted">{overflowNote(view.overflow)}</p>}
      <p aria-live="polite" className="sr-only">{said}</p>
      <ol className="divide-y divide-line rounded-md border border-line">
        {view.pins.map((p, i) => {
          const home = p.key === "home";
          return (
            <li key={p.key} data-pin={p.key}
              onDragOver={(e) => { if (!home) e.preventDefault(); }}
              onDrop={(e) => {
                e.preventDefault();
                const key = e.dataTransfer.getData("text/plain");
                const from = view.pins.find((x) => x.key === key);
                setDrag(null);
                if (from) move(from, p, i);
              }}
              className={cx("flex flex-wrap items-center gap-2 px-2 py-2", drag === p.key && "opacity-50")}>
              <span aria-hidden title={home ? "Home stays first" : "Drag to reorder"} data-drag-handle draggable={!home}
                onDragStart={(e) => {
                  setDrag(p.key); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", p.key);
                  const row = e.currentTarget.closest("li");
                  if (row) e.dataTransfer.setDragImage(row, 0, 0);
                }}
                onDragEnd={() => setDrag(null)}
                className={cx("select-none px-1 text-ink-faint", home ? "invisible" : "cursor-grab")}>⠿</span>
              <span className="min-w-0 flex-1">
                <Input key={p.label} defaultValue={p.label} maxLength={MAX_LABEL} aria-label={`Name for ${p.original}`} className={cx("h-9 w-full", TOUCH)}
                  onBlur={(e) => { if (e.target.value !== p.label) save(renamePin(view.saved, p.key, e.target.value)); }}
                  onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
                {p.label !== p.original && <span className="mt-0.5 block text-xs text-ink-muted">Originally {p.original}</span>}
              </span>
              {!home && view.groups.length > 0 && (
                <Select aria-label={`Heading for ${p.label}`} value={p.group ?? ""} className={cx("h-9 w-32", TOUCH)}
                  onChange={(e) => save(setGroup(view.saved, p.key, e.target.value || null))}>
                  <option value="">No heading</option>
                  {view.groups.map((g) => <option key={g} value={g}>{g}</option>)}
                </Select>
              )}
              <span className="flex items-center gap-1">
                <Button type="button" variant="ghost" size="sm" className={SQUARE} aria-label={`Move ${p.label} up`}
                  disabled={i <= 1} onClick={(e) => move(p, view.pins[i - 1], i - 1, e.currentTarget)}>↑</Button>
                <Button type="button" variant="ghost" size="sm" className={SQUARE} aria-label={`Move ${p.label} down`}
                  disabled={home || i === view.pins.length - 1} onClick={(e) => move(p, view.pins[i + 1], i + 1, e.currentTarget)}>↓</Button>
                {p.locked ? (
                  <span className="flex w-20 items-center justify-center gap-1 text-xs text-ink-muted" title="Your plant admin keeps this for everyone">
                    <Icon name="lock" className="size-3.5" /> Locked
                  </span>
                ) : (
                  <Button type="button" size="sm" className={cx("w-20", TOUCH, home && "invisible")} aria-label={`Unpin ${p.label}`}
                    onClick={() => save(unpinPage(view.saved, p.key, ctx))}>Unpin</Button>
                )}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function AddPages() {
  const { view, ctx, save } = useSidebar();
  const [query, setQuery] = useState("");
  const pinned = new Set(view.pins.map((p) => p.key));
  const q = query.trim().toLowerCase();
  const full = view.pins.length >= MAX_PINS;
  const found = PAGES.filter((p) => !pinned.has(p.key) && allowed(p.key, ctx)
    && (!q || [p.item.label, ...(p.item.aliases ?? [])].some((l) => l.toLowerCase().includes(q))));
  return (
    <section aria-label="Add a page" className="space-y-2">
      <h3 className={H}>Add a page</h3>
      <Input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Find a page" aria-label="Find a page" className={cx("h-9 w-full", TOUCH)} />
      {full && <p className="text-sm text-ink-muted">You have {MAX_PINS} pins, the most there can be. Unpin one to add another.</p>}
      <ul className="max-h-48 divide-y divide-line overflow-y-auto rounded-md border border-line">
        {found.map((p) => (
          <li key={p.key} className="flex items-center gap-2 px-3 py-1.5">
            <span className="flex-1 text-sm text-ink">{p.item.label}</span>
            <Button type="button" size="sm" className={TOUCH} disabled={full} aria-label={`Pin ${p.item.label}`}
              onClick={() => { const r = pinPage(view.saved, p.key, ctx); if (r.ok) save(r.prefs); }}>Pin</Button>
          </li>
        ))}
        {found.length === 0 && <li className="px-3 py-2 text-sm text-ink-muted">No other page matches.</li>}
      </ul>
    </section>
  );
}

function Headings() {
  const { view, save } = useSidebar();
  const [name, setName] = useState("");
  return (
    <section aria-label="Headings" className="space-y-2">
      <h3 className={H}>Your headings (optional)</h3>
      {view.groups.map((g) => (
        <div key={g} className="flex items-center gap-2">
          <Input defaultValue={g} maxLength={MAX_LABEL} aria-label={`Heading name ${g}`} className={cx("h-9 flex-1", TOUCH)}
            onBlur={(e) => { if (e.target.value !== g) save(renameGroup(view.saved, g, e.target.value)); }}
            onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
          <Button type="button" size="sm" className={TOUCH} aria-label={`Remove heading ${g}`} onClick={() => save(removeGroup(view.saved, g))}>Remove</Button>
        </div>
      ))}
      {view.groups.length < MAX_GROUPS && (
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); save(addGroup(view.saved, name)); setName(""); }}>
          <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={MAX_LABEL} aria-label="New heading" placeholder="Daily" className={cx("h-9 flex-1", TOUCH)} />
          <Button type="submit" size="sm" className={TOUCH} disabled={!name.trim()}>Add heading</Button>
        </form>
      )}
    </section>
  );
}

const serverRole = (r: Role) => (r === "line-owner" ? "line_owner" : r);

/** Owners and admins: the plant's default per role, and up to three pages nobody can unpin. */
function PlantDefaults({ pins }: { pins: ResolvedPin[] }) {
  const { ctx, plantId, plantSaved } = useSidebar();
  const [open, setOpen] = useState(false);
  const [plants, setPlants] = useState<Plant[]>([]);
  const [picked, setPicked] = useState<string | null>(null);
  const [plant, setPlant] = useState<PlantSidebar | null>(null);
  const [role, setRole] = useState<Role>(ctx.role ?? "line-owner");
  const [message, setMessage] = useState("");
  const id = picked ?? plantId ?? plants[0]?.id ?? null;

  useEffect(() => {
    if (!open) return;
    let live = true;
    listPlants().then((p) => { if (live) setPlants(p); }, () => { if (live) setMessage("Could not load the plants."); });
    return () => { live = false; };
  }, [open]);
  useEffect(() => {
    if (!open || !id) return;
    let live = true;
    getPlantSidebar(id).then((p) => { if (live) setPlant(p); }, () => { if (live) setMessage("Could not load this plant's sidebar."); });
    return () => { live = false; };
  }, [open, id]);

  if (ctx.admin === false) return null;
  const current = plant && plant.plant_id === id ? { ...plant, locked: [...new Set(plant.locked.map(canonicalKey))] } : null;

  const put = async (defaults: Record<string, string[]>, locked: string[], done: string) => {
    if (!id) return;
    try {
      const saved = await savePlantSidebar(id, { defaults, locked });
      setPlant(saved); plantSaved(saved); setMessage(done);
    } catch { setMessage("Could not save. Only a plant owner or admin can change this."); }
  };
  const names = (keys: string[]) => keys.map((k) => pageByKey(k)?.item.label ?? k).join(", ");
  const custom = current?.defaults[serverRole(role)];

  return (
    <section aria-label="Plant defaults" className="border-t border-line pt-3">
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} className={cx("flex w-full items-center gap-2 text-left", H, TOUCH)}>
        <Icon name="chevron" className={cx("size-3.5", !open && "rotate-180")} /> For everyone at a plant (admins)
      </button>
      {open && (
        <div className="mt-2 space-y-3">
          {plants.length > 1 && (
            <Select aria-label="Plant" value={id ?? ""} onChange={(e) => { setPicked(e.target.value); setMessage(""); }} className={cx("h-9 w-full", TOUCH)}>
              {plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          )}
          {!current ? <p className="text-sm text-ink-muted">{id ? "Loading…" : "Add a plant first."}</p> : (
            <>
              <fieldset className="space-y-2">
                <legend className="text-sm font-medium text-ink">Default for a role</legend>
                <Select aria-label="Role to set" value={role} onChange={(e) => { setRole(e.target.value as Role); setMessage(""); }} className={cx("h-9 w-full", TOUCH)}>
                  {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
                </Select>
                <p className="text-sm text-ink-muted">{custom ? `This plant: ${names(custom)}` : "Using the built-in default."}</p>
                <div className="flex flex-wrap gap-2">
                  <Button type="button" size="sm" className={TOUCH}
                    onClick={() => void put({ ...current.defaults, [serverRole(role)]: forEveryone(pins.map((p) => p.key)) }, current.locked, `Saved: the ${ROLE_LABEL[role]} default is your pins.`)}>
                    Use my pins as this default
                  </Button>
                  {custom && (
                    <Button type="button" size="sm" className={TOUCH}
                      onClick={() => { const next = { ...current.defaults }; delete next[serverRole(role)]; void put(next, current.locked, "Back to the built-in default."); }}>
                      Use the built-in default
                    </Button>
                  )}
                </div>
              </fieldset>
              <fieldset className="space-y-1">
                <legend className="text-sm font-medium text-ink">Locked for everyone ({current.locked.length} of {MAX_LOCKS})</legend>
                <div className="max-h-40 overflow-y-auto rounded-md border border-line px-3 py-1">
                  {PAGES.filter((p) => p.key !== "home" && !p.admin).map((p) => {
                    const on = current.locked.includes(p.key);
                    return (
                      <label key={p.key} className={cx("flex items-center gap-2 py-1 text-sm text-ink", TOUCH)}>
                        <input type="checkbox" checked={on} disabled={!on && current.locked.length >= MAX_LOCKS}
                          onChange={() => void put(current.defaults, toggleLock(current.locked, p.key), on ? `${p.item.label} unlocked.` : `${p.item.label} locked for everyone.`)} />
                        {p.item.label}
                      </label>
                    );
                  })}
                </div>
              </fieldset>
            </>
          )}
          <p role="status" className="text-sm text-ink-muted">{message}</p>
        </div>
      )}
    </section>
  );
}
