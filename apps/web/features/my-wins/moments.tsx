"use client";
/**
 * Small moments (brief 264): one short, calm line when a fix verifies or a goal is hit. No confetti, no sound, no
 * counter. It stays a few seconds and can be dismissed; with reduced motion it simply appears and disappears.
 * Anything can call showMoment(); mount <MomentHost /> once (the shell, or the My wins card as a fallback).
 */
import { useEffect, useId, useSyncExternalStore } from "react";
import { MOMENT_MS, momentText, type Moment, type MomentKind } from "./logic";

const listeners = new Set<() => void>();
const subscribe = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };
let current: (Moment & { id: number }) | null = null;
let n = 0;
const emit = () => listeners.forEach((f) => f());

export function showMoment(kind: MomentKind, subject: string, minutesPerMonth?: number | null) {
  current = { id: ++n, kind, text: momentText(kind, subject, minutesPerMonth) };
  emit();
}
export const hideMoment = () => { current = null; emit(); };

let hosts: string[] = [];
export function MomentHost() {
  const id = useId();
  useEffect(() => { hosts = [...hosts, id]; emit(); return () => { hosts = hosts.filter((h) => h !== id); emit(); }; }, [id]);
  const mine = useSyncExternalStore(subscribe, () => hosts[0] ?? "", () => "") === id;
  const m = useSyncExternalStore(subscribe, () => current, () => null);
  useEffect(() => {
    if (!m) return;
    const t = setTimeout(hideMoment, MOMENT_MS);
    return () => clearTimeout(t);
  }, [m]);
  if (!mine || !m) return null;
  return (
    <div data-shell-chrome className="pointer-events-none fixed inset-x-0 bottom-24 z-50 flex justify-center px-4 md:bottom-8">
      <p role="status" data-testid="moment" className="pointer-events-auto flex max-w-md items-center gap-3 rounded-md border border-line bg-surface px-4 py-2 text-sm text-ink shadow-pop">
        <span>{m.text}</span>
        <button type="button" onClick={hideMoment} aria-label="Dismiss" className="rounded px-1 text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">×</button>
      </p>
    </div>
  );
}
