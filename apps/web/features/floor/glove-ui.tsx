"use client";
/** Glove-friendly pieces (brief 251): hold-to-confirm, bottom sheet, swipe row, status mark and the thumb-zone dock. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import { useT } from "@/lib/i18n/use-locale";
import { HOLD_MS, holdProgress, sheetShouldClose, STATUS_MARK, swipeDirection, type Status, type SwipeDir } from "./glove";

/** Status by shape and word, so it still reads in glare or for a colour-blind person. Colour only backs it up. */
export function StatusMark({ status, label, className }: { status: Status; label?: string; className?: string }) {
  const { t } = useT();
  const m = STATUS_MARK[status];
  return (
    <span data-status={status} className={cx("inline-flex items-center gap-1.5 font-semibold", className)}>
      <span aria-hidden="true">{m.shape}</span>
      <span>{label ?? t(m.key)}</span>
    </span>
  );
}

/** A destructive action done by holding the button, not by answering a small dialog. Keyboard: hold Space or Enter. */
export function HoldButton({ children, onConfirm, holdMs = HOLD_MS, className, ...rest }: {
  children: ReactNode; onConfirm: () => void; holdMs?: number; className?: string; "data-testid"?: string; "aria-label"?: string;
}) {
  const { t } = useT();
  const [p, setP] = useState(0);
  const raf = useRef<number | null>(null);
  const t0 = useRef(0);
  const fired = useRef(false);
  const stop = useCallback(() => { if (raf.current !== null) cancelAnimationFrame(raf.current); raf.current = null; setP(0); }, []);
  const confirm = useRef(onConfirm);
  useEffect(() => { confirm.current = onConfirm; });
  const start = useCallback(() => {
    if (raf.current !== null) return;
    fired.current = false;
    t0.current = performance.now();
    const step = () => {
      const v = holdProgress(performance.now() - t0.current, holdMs);
      setP(v);
      if (v >= 1) { if (!fired.current) { fired.current = true; confirm.current(); } raf.current = null; return; }
      raf.current = requestAnimationFrame(step);
    };
    raf.current = requestAnimationFrame(step);
  }, [holdMs]);
  useEffect(() => stop, [stop]);
  return (
    <button type="button" {...rest} data-hold={p >= 1 ? "done" : p > 0 ? "holding" : "idle"}
      onPointerDown={start} onPointerUp={stop} onPointerLeave={stop} onPointerCancel={stop} onContextMenu={(e) => e.preventDefault()}
      onKeyDown={(e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); start(); } }}
      onKeyUp={(e) => { if (e.key === " " || e.key === "Enter") stop(); }} onBlur={stop}
      className={cx("relative inline-flex min-h-14 select-none touch-none items-center justify-center overflow-hidden rounded-lg border-2 border-danger bg-surface px-4 text-base font-semibold text-danger", className)}>
      <span aria-hidden="true" className="absolute inset-y-0 left-0 bg-danger-soft" style={{ width: `${p * 100}%` }} />
      <span className="relative">{children}<span className="sr-only">{t("glove.hold_sr")}</span></span>
      <span className="relative ml-2 text-sm font-normal text-ink-muted" aria-hidden="true">{t("glove.hold")}</span>
    </button>
  );
}

/** Sheet from the bottom edge, in thumb reach. Pull down on the handle (or press Escape, or the Close button) to leave. */
export function BottomSheet({ open, title, onClose, children }: { open: boolean; title: string; onClose: () => void; children: ReactNode }) {
  const { t } = useT();
  const [dy, setDy] = useState(0);
  const y0 = useRef<number | null>(null);
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end bg-black/50" onClick={onClose} data-testid="bottom-sheet-backdrop">
      <div role="dialog" aria-modal="true" aria-label={title} data-testid="bottom-sheet" onClick={(e) => e.stopPropagation()}
        style={{ transform: `translateY(${dy}px)` }}
        className="max-h-[85vh] w-full overflow-y-auto rounded-t-2xl border-t-2 border-ink bg-surface px-4 pb-[max(1rem,env(safe-area-inset-bottom))] text-ink">
        <div className="flex touch-none justify-center py-3" aria-hidden="true"
          onPointerDown={(e) => { y0.current = e.clientY; (e.target as HTMLElement).setPointerCapture?.(e.pointerId); }}
          onPointerMove={(e) => { if (y0.current !== null) setDy(Math.max(0, e.clientY - y0.current)); }}
          onPointerUp={() => { if (sheetShouldClose(dy)) onClose(); y0.current = null; setDy(0); }}>
          <span className="h-1.5 w-16 rounded-full bg-ink/60" />
        </div>
        <h2 className="mb-3 text-xl font-bold">{title}</h2>
        <div className="space-y-3">{children}</div>
        <button type="button" onClick={onClose} className="mt-4 inline-flex min-h-14 w-full items-center justify-center rounded-lg border-2 border-ink/70 bg-surface text-base font-semibold">{t("glove.close")}</button>
      </div>
    </div>
  );
}

/** A row that also answers to a swipe: the same action as its button, for a hand that cannot hit a small target. */
export function SwipeRow({ children, onSwipe, hint }: { children: ReactNode; onSwipe: (dir: Exclude<SwipeDir, null>) => void; hint?: string }) {
  const p = useRef<{ x: number; y: number } | null>(null);
  return (
    <div data-swipe-row onTouchStart={(e) => { const t = e.touches[0]; p.current = { x: t.clientX, y: t.clientY }; }}
      onTouchEnd={(e) => {
        const s = p.current; p.current = null; const t = e.changedTouches[0];
        if (!s) return;
        const d = swipeDirection(t.clientX - s.x, t.clientY - s.y);
        if (d) onSwipe(d);
      }}>
      {children}
      {hint && <p className="mt-1 text-sm text-ink-muted">{hint}</p>}
    </div>
  );
}

/** The thumb zone: the primary actions pinned to the bottom edge of a phone. Pages add `pb-28` so nothing hides behind it. */
export function ThumbDock({ label, children }: { label: string; children: ReactNode }) {
  return (
    <nav aria-label={label} data-testid="thumb-dock"
      className="fixed inset-x-0 bottom-0 z-40 border-t-2 border-ink bg-surface px-3 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] print:hidden">
      <div className="mx-auto grid max-w-5xl grid-cols-3 gap-3">{children}</div>
    </nav>
  );
}
