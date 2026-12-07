"use client";
import Link from "next/link";
import { useState } from "react";
import { isAiNotConfigured, API_CONFIGURED, askCopilot } from "@/lib/api";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Input, Skeleton, cx } from "@/components/ui/primitives";
import type { ChatTurn, CopilotAnswer, Device, StoreroomItem } from "@/lib/types";

type Turn = ChatTurn & { citations?: string[] };

export const COPILOT_DISCLAIMER = "AI answers can be wrong. They explain; they never decide whether a part is compatible or safe to install. Check the cited records.";

/** Chat panel. `scope` names what it is about (for example one device); `className` sizes it. */
export function Copilot({ devices, items, scope, suggestions, className }: {
  devices: Device[]; items: StoreroomItem[]; scope?: string; suggestions?: string[]; className?: string;
}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [notConfigured, setNotConfigured] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function ask(question: string) {
    if (!question || busy) return;
    setQ("");
    setError(null);
    setBusy(true);
    const history: ChatTurn[] = turns.map(({ role, text }) => ({ role, text }));
    setTurns((t) => [...t, { role: "user", text: question }]);
    try {
      const a: CopilotAnswer = await askCopilot(question, devices, items, history);
      setTurns((t) => [...t, { role: "assistant", text: a.text, citations: a.citations }]);
    } catch (err) {
      if (isAiNotConfigured(err)) setNotConfigured(true);
      else setError(err);
    } finally {
      setBusy(false);
    }
  }

  function send(e: React.FormEvent) {
    e.preventDefault();
    void ask(q.trim());
  }

  return (
    <aside aria-label="Copilot" className={cx("flex h-fit max-h-[80vh] flex-col rounded-lg border border-line bg-surface shadow-card", className)}>
      <div className="border-b border-line px-4 py-3">
        <h2 className="text-sm font-semibold text-ink">Ask Copilot</h2>
        <p className="mt-0.5 text-xs text-ink-muted">
          {scope ? <>Scoped to <span className="font-mono text-ink">{scope}</span>{items.length ? " and the storeroom" : ""}.</> : "AI · explains, does not decide."}
        </p>
      </div>
      {notConfigured ? (
        <p role="status" className="m-4 rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink-muted">
          AI not configured. The server has no AI provider set up; installed-base and spares data are unaffected.
        </p>
      ) : (
        <>
          <ol className="min-h-24 flex-1 space-y-3 overflow-y-auto px-4 py-3">
            {turns.length === 0 && (
              <li className="text-sm text-ink-muted">
                Ask about {scope ? "this device" : "these devices"}{items.length ? " and the storeroom" : ""}.{!API_CONFIGURED && " Offline: answers are mock."}
                {suggestions && suggestions.length > 0 && (
                  <span className="mt-2 flex flex-wrap gap-2">
                    {suggestions.map((s) => (
                      <button key={s} type="button" onClick={() => void ask(s)}
                        className="min-h-10 rounded-md border border-line bg-surface-sunken px-2.5 py-1 text-left text-xs text-ink hover:border-line-strong sm:min-h-0">
                        {s}
                      </button>
                    ))}
                  </span>
                )}
              </li>
            )}
            {turns.map((t, i) => (
              <li key={i} className={t.role === "user"
                ? "ml-6 rounded-lg bg-surface-sunken px-3 py-2"
                : "mr-2 rounded-lg border border-dashed border-info/40 px-3 py-2"}>
                <span className={cx("mb-1 block text-xs font-medium", t.role === "user" ? "text-ink-muted" : "text-info")}>
                  {t.role === "user" ? "You" : "Copilot · AI suggestion · needs review"}
                </span>
                <span className="whitespace-pre-wrap text-sm text-ink">{t.text}</span>
                {t.citations && t.citations.length > 0 && (
                  <span className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-line pt-2 text-xs text-ink-muted">
                    Sources:
                    {t.citations.map((c) => (
                      <Link key={c} className="rounded bg-surface-sunken px-1.5 py-0.5 font-mono text-ink underline-offset-2 hover:underline"
                        href={`/devices/${encodeURIComponent(c)}`}>{c}</Link>
                    ))}
                  </span>
                )}
              </li>
            ))}
            {busy && (
              <li aria-label="Copilot is answering" className="grid gap-1.5"><Skeleton className="h-3 w-3/4" /><Skeleton className="h-3 w-1/2" /></li>
            )}
          </ol>
          {error != null && <div className="px-4 pb-2"><ErrorNotice error={error} /></div>}
          <form onSubmit={send} className="flex gap-2 border-t border-line px-4 py-3">
            <Input value={q} onChange={(e) => setQ(e.target.value)} aria-label="Ask the copilot" placeholder="Ask a question…" className="h-10 min-w-0 flex-1 sm:h-9" />
            <Button type="submit" variant="primary" className="h-10 sm:h-9" disabled={busy || !q.trim()}>Ask</Button>
          </form>
          <p className="px-4 pb-3 text-xs text-ink-faint">{COPILOT_DISCLAIMER}</p>
        </>
      )}
    </aside>
  );
}
