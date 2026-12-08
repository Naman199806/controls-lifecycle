"use client";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, Field, Input, cx } from "@/components/ui/primitives";
import { logEvent, uploadPhoto } from "./api";
import { QUICK_ACTIONS, buildEvent, isBackdated, localToIso, type QuickAction, type QuickValues } from "./logic";
import { useSpeech } from "./use-speech";

const NAME_KEY = "incident-author-name";

const NAME_EVENT = "incident-author-name-change";

function subscribeName(cb: () => void) {
  window.addEventListener(NAME_EVENT, cb);
  window.addEventListener("storage", cb);
  return () => { window.removeEventListener(NAME_EVENT, cb); window.removeEventListener("storage", cb); };
}

/** The name shown on your entries, kept in this browser (accounts carry no display name yet). */
export function useAuthorName(): [string, (v: string) => void] {
  const name = useSyncExternalStore(subscribeName, () => window.localStorage.getItem(NAME_KEY) ?? "", () => "");
  return [name, (v: string) => { window.localStorage.setItem(NAME_KEY, v); window.dispatchEvent(new Event(NAME_EVENT)); }];
}

function startFor(c: { kind: string } | null | undefined): QuickAction | null {
  if (!c) return null;
  return QUICK_ACTIONS.find((q) => q.kind === c.kind && !q.result && q.input !== "photo")
    ?? QUICK_ACTIONS.find((q) => q.key === "note")!;
}

const textArea = "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:outline-none focus:ring-2 focus:ring-accent";

function MicButton({ onText }: { onText: (t: string) => void }) {
  const s = useSpeech(onText);
  if (!s.supported) return null;
  return (
    <Button size="sm" variant="ghost" onClick={s.listening ? s.stop : s.start} aria-pressed={s.listening}
      aria-label={s.listening ? "Stop dictation" : "Dictate with the browser's speech input"}>
      <span aria-hidden>{s.listening ? "■" : "🎙"}</span> {s.listening ? "Listening…" : "Speak"}
    </Button>
  );
}

/** One-tap logging for gloves, noise and hurry: big buttons, one short field, optional photo and earlier time. */
export function QuickLog({ incidentId, onLogged, correcting, onCancelCorrect, disabled }: {
  incidentId: string;
  onLogged: () => void;
  correcting?: { id: string; label: string; text: string; kind: string } | null;
  onCancelCorrect?: () => void;
  disabled?: boolean;
}) {
  // A correction remounts this panel (key = the corrected event), so its start state comes from the props.
  const [active, setActive] = useState<QuickAction | null>(() => startFor(correcting));
  const [v, setV] = useState<QuickValues>(() => (correcting ? { text: correcting.text } : {}));
  const [file, setFile] = useState<File | null>(null);
  const [showWhen, setShowWhen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [name, setName] = useAuthorName();
  const textRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => { if (active) textRef.current?.focus(); }, [active]);

  const set = (k: keyof QuickValues) => (e: { target: { value: string } }) => setV((x) => ({ ...x, [k]: e.target.value }));
  const reset = () => { setActive(null); setV({}); setFile(null); setShowWhen(false); setError(null); onCancelCorrect?.(); };

  async function submit() {
    if (!active) return;
    setError(null);
    if (active.input === "photo") {
      if (!file) { setError(new Error("Take or choose a photo first.")); return; }
      setBusy(true);
      try { await uploadPhoto(incidentId, file, (v.text ?? "").trim(), name.trim() || null); reset(); onLogged(); }
      catch (e) { setError(e); } finally { setBusy(false); }
      return;
    }
    const built = buildEvent(active, { ...v, authorName: name });
    if ("error" in built) { setError(new Error(built.error)); return; }
    setBusy(true);
    try {
      await logEvent(incidentId, { ...built.event, corrects: correcting?.id ?? null });
      reset();
      onLogged();
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  const backdated = isBackdated(localToIso(v.when));
  return (
    <Card className="px-4 py-3" aria-label="Log an event">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-ink">{correcting ? `Correct ${correcting.label}` : "Log what you did"}</h2>
        <label className="flex items-center gap-2 text-xs text-ink-muted">
          Your name
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Shown on your entries"
            className="h-8 w-40 rounded-md border border-line-strong bg-surface px-2 text-xs text-ink focus:outline-none focus:ring-2 focus:ring-accent" />
        </label>
      </div>
      {!active ? (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
          {QUICK_ACTIONS.map((q) => (
            <button key={q.key} type="button" disabled={disabled} onClick={() => { setActive(q); setV({}); }}
              className={cx("min-h-12 rounded-md border px-3 py-2 text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-accent disabled:opacity-50",
                q.result === "worked" ? "border-success/40 bg-success-soft text-success"
                  : q.result === "did_not_work" ? "border-danger/40 bg-danger-soft text-danger"
                    : q.key === "handover" ? "border-accent bg-accent-soft text-accent-strong"
                      : "border-line-strong bg-surface text-ink hover:bg-surface-sunken")}>
              {q.label}
            </button>
          ))}
        </div>
      ) : (
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
          <p className="text-sm font-semibold text-ink">{correcting ? "Correction" : active.label}</p>
          {active.input === "part" && (
            <div className="grid grid-cols-3 gap-2">
              <div className="col-span-2"><Field label="Catalog number"><Input value={v.catalog ?? ""} onChange={set("catalog")} placeholder="1756-IF16" className="font-mono" autoFocus /></Field></div>
              <Field label="Qty"><Input inputMode="numeric" value={v.qty ?? ""} onChange={set("qty")} placeholder="1" /></Field>
            </div>
          )}
          {active.input === "measurement" && (
            <div className="grid grid-cols-3 gap-2">
              <div className="col-span-2"><Field label="Value"><Input inputMode="decimal" value={v.value ?? ""} onChange={set("value")} placeholder="4.2" autoFocus /></Field></div>
              <Field label="Unit"><Input value={v.unit ?? ""} onChange={set("unit")} placeholder="bar" /></Field>
            </div>
          )}
          {active.input === "handover" && (
            <div className="grid grid-cols-2 gap-2">
              <Field label="From"><Input value={v.from ?? name} onChange={set("from")} placeholder="Ana (day shift)" /></Field>
              <Field label="To"><Input value={v.to ?? ""} onChange={set("to")} placeholder="Raj (night shift)" /></Field>
            </div>
          )}
          {active.input === "photo" && (
            <Field label="Photo">
              <input type="file" accept="image/png,image/jpeg,image/webp" capture="environment"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="block w-full text-sm text-ink file:mr-3 file:h-10 file:rounded-md file:border file:border-line-strong file:bg-surface file:px-3 file:text-sm" />
            </Field>
          )}
          <div>
            <div className="mb-1 flex items-center justify-between gap-2">
              <label htmlFor="quick-text" className="text-xs font-medium text-ink">
                {active.input === "handover" ? "Where we are / next step (required)" : active.input === "photo" ? "Caption" : "What"}
              </label>
              <MicButton onText={(t) => setV((x) => ({ ...x, text: x.text ? `${x.text} ${t}` : t }))} />
            </div>
            <textarea id="quick-text" ref={textRef} rows={active.input === "handover" ? 3 : 2} value={v.text ?? ""}
              onChange={set("text")} placeholder={active.placeholder} className={textArea} maxLength={4000} />
          </div>
          <div>
            <button type="button" className="text-xs font-medium text-ink-muted underline underline-offset-2"
              onClick={() => setShowWhen((x) => !x)} aria-expanded={showWhen}>
              {showWhen ? "Use the current time" : "This happened earlier"}
            </button>
            {showWhen && (
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                <Field label="When"><Input type="datetime-local" value={v.when ?? ""} onChange={set("when")} /></Field>
                {backdated && (
                  <Field label="Why the earlier time (required)" hint="Shown on the event as backdated">
                    <Input value={v.backdateReason ?? ""} onChange={set("backdateReason")} placeholder="Operator told me at shift start" />
                  </Field>
                )}
              </div>
            )}
          </div>
          {error != null && <ErrorNotice error={error} />}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" disabled={busy}>{busy ? "Saving…" : correcting ? "Save correction" : `Log ${active.label.toLowerCase()}`}</Button>
            <Button onClick={reset} disabled={busy}>Cancel</Button>
          </div>
          <p className="text-xs text-ink-faint">Saved with the server&apos;s time. Entries are never changed: a mistake is fixed with a correction.</p>
        </form>
      )}
    </Card>
  );
}
