"use client";
/** Act at once, then offer Undo for 10 seconds. `undoable(message, reverse)` is called after the action succeeded. */
import { createContext, useContext, useEffect, useMemo, useReducer, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/primitives";
import { UndoQueue } from "./logic";

const Ctx = createContext<((message: string, undo: () => Promise<void>) => void) | null>(null);

export function UndoProvider({ children }: { children: ReactNode }) {
  const [queue] = useState(() => new UndoQueue());
  const [, rerender] = useReducer((n: number) => n + 1, 0);
  useEffect(() => { const t = setInterval(() => { const n = queue.items.length; queue.expire(); if (queue.items.length !== n) rerender(); }, 1000); return () => clearInterval(t); }, [queue]);
  const push = useMemo(() => (m: string, u: () => Promise<void>) => { queue.push(m, u); rerender(); }, [queue]);
  return (
    <Ctx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 left-1/2 z-[60] flex -translate-x-1/2 flex-col gap-2" aria-live="polite">
        {queue.items.map((i) => (
          <div key={i.id} role="status" className="flex items-center gap-3 rounded-lg border border-line bg-surface px-4 py-2 text-sm shadow-pop">
            <span>{i.failed ? `${i.message}: ${i.failed}` : i.message}</span>
            <Button size="sm" onClick={async () => { await queue.run(i.id); rerender(); }}>{i.failed ? "Try again" : "Undo"}</Button>
            <Button size="sm" variant="ghost" aria-label="Dismiss" onClick={() => { queue.dismiss(i.id); rerender(); }}>✕</Button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useUndo() {
  const push = useContext(Ctx);
  return push ?? (() => { /* no provider (tests, embeds): the action already happened, there is just no undo toast */ });
}
