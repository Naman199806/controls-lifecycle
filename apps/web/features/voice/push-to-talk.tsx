"use client";
/** The big push-to-talk button. Works with gloves: hold to talk and release to send, or tap once to start and tap
 *  again to send (a glove often cannot hold a touch steady). Keyboard: Space or Enter toggles. 128px target. */
import { useRef } from "react";
import { cx } from "@/components/ui/primitives";

const HOLD_MS = 400;

export function PushToTalk({ listening, busy, disabled, label, listeningLabel, onStart, onStop }: {
  listening: boolean;
  busy: boolean;
  disabled?: boolean;
  label: string;
  listeningLabel: string;
  onStart: () => void;
  onStop: () => void;
}) {
  const downAt = useRef<number | null>(null);
  const startedHere = useRef(false);

  const down = (e: React.PointerEvent) => {
    if (disabled || busy) return;
    e.preventDefault();
    (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    downAt.current = Date.now();
    if (!listening) { startedHere.current = true; onStart(); } else startedHere.current = false;
  };
  const up = () => {
    if (downAt.current === null) return;
    const held = Date.now() - downAt.current;
    downAt.current = null;
    // A long press that started listening ends it; a short tap leaves it on (tap again to send).
    if (listening || startedHere.current) {
      if (!startedHere.current || held >= HOLD_MS) onStop();
    }
  };
  const key = (e: React.KeyboardEvent) => {
    if (e.key !== " " && e.key !== "Enter") return;
    e.preventDefault();
    if (disabled || busy) return;
    if (listening) onStop(); else onStart();
  };

  return (
    <button
      type="button"
      aria-pressed={listening}
      aria-label={listening ? listeningLabel : label}
      disabled={disabled || busy}
      onPointerDown={down}
      onPointerUp={up}
      onPointerCancel={up}
      onKeyDown={key}
      onContextMenu={(e) => e.preventDefault()}
      className={cx(
        "relative flex size-32 shrink-0 touch-none select-none flex-col items-center justify-center gap-1 rounded-full border-4 text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-accent/50 disabled:cursor-not-allowed disabled:opacity-50",
        listening ? "border-danger bg-danger text-white" : "border-accent-strong bg-accent text-accent-ink hover:bg-accent-strong hover:text-white",
      )}
    >
      <MicIcon />
      <span className="max-w-[7rem] text-center leading-tight">{listening ? listeningLabel : label}</span>
      {listening && <span aria-hidden className="absolute inset-0 animate-ping rounded-full border-4 border-danger/40" />}
    </button>
  );
}

function MicIcon() {
  return (
    <svg aria-hidden viewBox="0 0 24 24" className="size-8" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round">
      <rect x="9" y="2" width="6" height="12" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v4M8 22h8" />
    </svg>
  );
}
