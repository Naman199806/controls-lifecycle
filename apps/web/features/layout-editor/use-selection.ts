/**
 * Brief 350: what is picked (several items, or one link), the clipboard, the keys that work on them, and the words said
 * about it all. The drawing itself and its history stay with the editor, which passes them in.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { copyItems, moveItems, pasteClip, pickAll, removeItems, turnItems, type Clip } from "./arrange";
import { removeLink } from "./logic";
import { sayChange, sayCopy, sayPicked } from "./say";
import type { Drawing } from "./types";
import type { Unit } from "./units";

interface Options {
  drawing: Drawing;
  /** The drawing as it is this moment (several changes can happen before the next render). */
  current: () => Drawing;
  apply: (fn: (d: Drawing) => Drawing) => void;
  newId: () => string;
  grid: number;
  unit: Unit;
  editable: boolean;
  onUndo: () => void;
  onRedo: () => void;
  onEscape: () => void;
}

/** Keys for the floor work only there: in the drawing, on the bar of what is picked, or with nothing else in hand. */
const onTheFloor = (t: Element | null) => !t || t === document.body || !!t.closest?.("[data-drawing], [data-picked]");

export function useSelection(o: Options) {
  const [picked, setPicked] = useState<string[]>([]);
  const [several, setSeveral] = useState(false);
  const [said, setSaid] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const clip = useRef<{ clip: Clip; step: number } | null>(null);
  const [canPaste, setCanPaste] = useState(false);
  const { current, apply, drawing } = o;

  const selected = useMemo(() => {
    const here = new Set([...drawing.items.map((i) => i.id), ...drawing.links.map((l) => l.id)]);
    return picked.filter((id) => here.has(id));
  }, [picked, drawing]);

  const select = useCallback((ids: string[]) => {
    setPicked(ids);
    setNote(null);
    setSaid(sayPicked(current(), ids));
  }, [current]);

  const tell = (text: string) => { setNote(text); setSaid(text); };

  const copy = () => {
    const c = copyItems(current(), selected);
    if (c.items.length) { clip.current = { clip: c, step: 0 }; setCanPaste(true); }
    if (c.items.length || c.machines.length) tell(sayCopy(c.items.length, c.machines));
  };
  const put = (c: Clip, step: number) => {
    const out = pasteClip(current(), c, step, o.newId);
    apply(() => out.drawing);
    select(out.ids);
    setSaid(`${out.ids.length} pasted.`);
  };
  const paste = () => {
    if (!clip.current) return tell("Nothing copied yet.");
    put(clip.current.clip, ++clip.current.step);
  };
  const duplicate = () => {
    const c = copyItems(current(), selected);
    if (c.items.length) put(c, 1);
    if (c.machines.length) tell(sayCopy(c.items.length, c.machines).replace(/^Copied/, "Duplicated"));
  };

  const turn = (deg = 90) => {
    if (turnItems(current(), selected, deg) === current()) return tell("No room to turn it here, or it is locked.");
    apply((d) => turnItems(d, selected, deg));
  };
  const remove = () => {
    const d = current();
    if (d.links.some((l) => l.id === selected[0])) { apply((x) => removeLink(x, selected[0])); return setPicked([]); }
    const next = removeItems(d, selected);
    if (next === d) return tell("It is locked. Unlock it to remove it.");
    apply(() => next);
    setPicked(selected.filter((id) => next.items.some((i) => i.id === id)));
  };

  /** Enter and Space on a focused item: pick it, or with Shift (or "pick several" on) add it and take it away. */
  const toggle = (e: KeyboardEvent, id: string) => {
    if (!e.shiftKey && !several) return select([id]);
    setSeveral(true);
    // The first one was picked by tabbing to it: it stays, and focus stops replacing the pick.
    if (!several && selected.length === 1 && selected[0] === id) return setSaid("Picking several. Tab to another and press Shift and Space to add it.");
    select(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);
  };

  const onKey = (e: globalThis.KeyboardEvent) => {
    const t = e.target as Element | null;
    if (t?.closest?.("input, textarea, select, [role=dialog]")) return;
    const k = e.key.toLowerCase(), mod = e.ctrlKey || e.metaKey;
    if (e.key === "Escape") { setSeveral(false); select([]); return o.onEscape(); }
    if (mod && (k === "z" || k === "y")) { e.preventDefault(); return k === "y" || e.shiftKey ? o.onRedo() : o.onUndo(); }
    if (!onTheFloor(t)) return;
    const step = (o.grid || 10) * (e.shiftKey ? 10 : 1);
    const by: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (mod && k === "a") select(pickAll(current()));
    else if (mod && k === "v") paste();
    else if (!selected.length) return;
    else if (mod && k === "c") copy();
    else if (mod && k === "d") duplicate();
    else if (by[e.key]) apply((d) => moveItems(d, selected, ...by[e.key], o.grid));
    else if (e.key === "Delete" || e.key === "Backspace") remove();
    else if (k === "r" && !mod) turn(e.shiftKey ? -90 : 90);
    else return;
    e.preventDefault();
  };
  const keys = useRef(onKey);
  useEffect(() => { keys.current = onKey; });
  useEffect(() => {
    if (!o.editable) return;
    const listen = (e: globalThis.KeyboardEvent) => keys.current(e);
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, [o.editable]);

  return {
    selected, select, several, setSeveral, note, canPaste, said, copy, paste, duplicate, remove, turn, toggle,
    /** Say what a change did; called once for each change of the drawing. */
    changed: useCallback((before: Drawing, after: Drawing) => { setNote(null); setSaid(sayChange(before, after, o.unit)); }, [o.unit]),
    say: setSaid,
  };
}
