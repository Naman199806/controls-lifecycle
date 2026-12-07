"use client";
import Link from "next/link";
import { useState } from "react";
import { AiNotConfigured, API_CONFIGURED, askCopilot } from "@/lib/api";
import type { ChatTurn, CopilotAnswer, Device, StoreroomItem } from "@/lib/types";

type Turn = ChatTurn & { citations?: string[] };

export default function Copilot({ devices, items }: { devices: Device[]; items: StoreroomItem[] }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [notConfigured, setNotConfigured] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const question = q.trim();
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
      if (err instanceof AiNotConfigured) setNotConfigured(true);
      else setError(err instanceof Error ? err.message : "Request failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <aside aria-label="Copilot" className="flex h-fit max-h-[80vh] flex-col border border-slate-300 bg-white">
      <h2 className="border-b border-slate-300 bg-slate-200 px-2 py-1.5 font-semibold">
        Copilot <span className="ml-1 text-xs font-normal text-slate-600">AI - explains, does not decide</span>
      </h2>
      {notConfigured ? (
        <p role="status" className="m-2 border border-slate-300 bg-slate-50 p-2 text-slate-700">
          AI not configured. The server has no AI provider set up; installed-base and spares data above are unaffected.
        </p>
      ) : (
        <>
          <ol className="min-h-24 flex-1 space-y-2 overflow-y-auto p-2">
            {turns.length === 0 && (
              <li className="text-slate-500">
                Ask about these devices{items.length ? " and the storeroom" : ""}.{!API_CONFIGURED && " (Offline: answers are mock.)"}
              </li>
            )}
            {turns.map((t, i) => (
              <li key={i} className={t.role === "user" ? "bg-sky-50 p-1.5" : "border border-slate-200 p-1.5"}>
                <span className="block text-xs uppercase text-slate-500">{t.role === "user" ? "You" : "Copilot (AI proposal)"}</span>
                <span className="whitespace-pre-wrap">{t.text}</span>
                {t.citations && t.citations.length > 0 && (
                  <span className="mt-1 block text-xs text-slate-600">
                    Cited:{" "}
                    {t.citations.map((c, j) => (
                      <span key={c}>
                        {j > 0 && ", "}
                        <Link className="text-sky-800 underline" href={`/devices/${encodeURIComponent(c)}`}>{c}</Link>
                      </span>
                    ))}
                  </span>
                )}
              </li>
            ))}
            {busy && <li className="text-slate-500">Thinking…</li>}
          </ol>
          {error && <p role="alert" className="mx-2 mb-2 border border-red-300 bg-red-50 p-1.5 text-red-800">{error}</p>}
          <form onSubmit={send} className="flex gap-1 border-t border-slate-300 p-2">
            <input value={q} onChange={(e) => setQ(e.target.value)} aria-label="Ask the copilot" placeholder="Ask a question…" className="min-w-0 flex-1 border border-slate-400 px-2 py-1" />
            <button disabled={busy || !q.trim()} className="border border-slate-400 bg-white px-3 py-1 hover:bg-slate-200 disabled:opacity-50">Ask</button>
          </form>
        </>
      )}
    </aside>
  );
}
