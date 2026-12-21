/**
 * Autosave: after a pause in the changes, send the latest one. One request at a time, so versions land in order; a change
 * made during a save is sent after it; a failed save keeps the change for the next try. Timers are passed in for tests.
 */
export type SaveState = { kind: "idle" } | { kind: "unsaved" } | { kind: "saving" } | { kind: "saved" } | { kind: "failed"; error: unknown };

export interface SaverOptions<T, R> {
  save: (value: T) => Promise<R>;
  delay: number;
  onState: (s: SaveState) => void;
  onSaved: (result: R) => void;
  schedule?: (fn: () => void, ms: number) => () => void;
}

const later = (fn: () => void, ms: number) => { const t = setTimeout(fn, ms); return () => clearTimeout(t); };

export function createSaver<T, R>({ save, delay, onState, onSaved, schedule = later }: SaverOptions<T, R>) {
  let pending: { value: T } | null = null;
  let running: Promise<void> | null = null;
  let cancel: (() => void) | null = null;
  let last: R | null = null;

  const stop = () => { cancel?.(); cancel = null; };

  async function drain() {
    while (pending) {
      const sending = pending;
      pending = null;
      onState({ kind: "saving" });
      try {
        last = await save(sending.value);
      } catch (error) {
        pending ??= sending;
        onState({ kind: "failed", error });
        throw error;
      }
      onSaved(last);
      onState({ kind: pending ? "unsaved" : "saved" });
    }
  }

  /** Save what is pending now; resolves with the newest saved result (null when nothing was ever saved). */
  async function flush(): Promise<R | null> {
    stop();
    running ??= drain().finally(() => { running = null; });
    await running;
    return last;
  }

  return {
    flush,
    change(value: T) {
      pending = { value };
      stop();
      onState({ kind: "unsaved" });
      cancel = schedule(() => { void flush().catch(() => {}); }, delay);
    },
    dirty: () => pending !== null || running !== null,
    /** Another version was loaded: what was waiting no longer applies. */
    reset() { stop(); pending = null; last = null; onState({ kind: "idle" }); },
  };
}
