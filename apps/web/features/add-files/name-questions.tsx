"use client";
/**
 * "Is this the same line?" (brief 329). For each name a file uses that is not ours: ask about the likely one, or say
 * what was expected and offer the choice. A yes or a no is remembered for every later file; nothing merges without one.
 */
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Select } from "@/components/ui/primitives";
import { answerName, checkNames, type CheckedNames, type NameKind } from "./names-api";

export function NameQuestions({ kind, names, lineId, plantId, onAnswered, allowNone }: {
  kind: NameKind; names: string[]; lineId?: string; plantId?: string; allowNone?: boolean;
  /** After an answer is saved: read or import again. */
  onAnswered?: () => void;
}) {
  const [got, setGot] = useState<CheckedNames | null>(null);
  const [picked, setPicked] = useState<Record<string, string>>({});
  const [said, setSaid] = useState<Record<string, string>>({});
  const [round, setRound] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const key = JSON.stringify(names);

  useEffect(() => {
    let live = true;
    checkNames(kind, names, { lineId, plantId }).then((r) => live && setGot(r), (e) => live && setError(e));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` stands for `names`
  }, [kind, key, lineId, plantId, round]);

  const answer = async (name: string, targetId: string, same: boolean, label: string) => {
    setBusy(true); setError(null);
    try {
      await answerName(kind, name, targetId, same);
      if (same) { setSaid((s) => ({ ...s, [name]: label })); onAnswered?.(); }
      setRound((n) => n + 1);
    } catch (e) { setError(e); } finally { setBusy(false); }
  };

  const none = async (name: string) => {
    setBusy(true); setError(null);
    try {
      await answerName(kind, name, null, false);
      onAnswered?.();
      setRound((n) => n + 1);
    } catch (e) { setError(e); } finally { setBusy(false); }
  };

  // With `allowNone` the names are the ones rows still wait for, so each gets a question, also one that two lines share.
  const open = got?.items.filter((i) => i.status === "ask" || i.status === "none" || (allowNone && i.status !== "other" && !said[i.name])) ?? [];
  const shared = (name: string) => (got?.options.filter((o) => o.name.toLowerCase() === name.toLowerCase()).length ?? 0) > 1;
  const called = (o: { name: string; line_name: string }) => (kind === "machine" && shared(o.name) ? `${o.name} (${o.line_name})` : o.name);
  const done = Object.entries(said);
  if (error == null && open.length === 0 && done.length === 0) return null;
  const expected = [...new Set(got?.options.map((o) => o.name))];
  return (
    <section aria-label={kind === "line" ? "Line names to check" : "Machine names to check"} className="space-y-2 text-sm">
      {done.map(([name, label]) => <p key={name} role="status" className="text-success">“{name}” is {label}. Remembered for later files.</p>)}
      {open.map((i) => (
        <div key={i.name} className="flex flex-wrap items-center gap-2 rounded-md border border-line-strong bg-surface-sunken px-3 py-2">
          {i.status === "ask" && i.target ? (
            <>
              <p className="text-ink">Is “{i.name}” the same {kind} as “{i.target.name}”{kind === "machine" ? ` on ${i.target.line_name}` : ""}?</p>
              <Button size="sm" disabled={busy} onClick={() => answer(i.name, i.target!.id, true, i.target!.name)}>Yes, the same</Button>
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => answer(i.name, i.target!.id, false, "")}>No</Button>
            </>
          ) : expected.length === 0 ? (
            <p className="text-ink-muted">No {kind} is called “{i.name}” yet. It will be new.</p>
          ) : (
            <>
              <p className="text-ink">{i.status === "exact" || i.status === "known" ? `Which ${kind} is “${i.name}”? More than one could be meant.` : `No ${kind} is called “${i.name}”. ${i.closest?.length ? `Closest names: ${i.closest.map(called).join(", ")}.` : `Expected one of: ${expected.slice(0, 8).join(", ")}${expected.length > 8 ? "…" : ""}.`}`}</p>
              <Select aria-label={`Which ${kind} is ${i.name}`} className="h-10 w-56" value={picked[i.name] ?? ""}
                onChange={(e) => setPicked((p) => ({ ...p, [i.name]: e.target.value }))}>
                <option value="">Choose one</option>
                {[...(i.closest ?? []), ...got!.options.filter((o) => !i.closest?.some((c) => c.id === o.id))].map((o) => <option key={o.id} value={o.id}>{o.name}{kind === "machine" ? ` (${o.line_name})` : ""}</option>)}
              </Select>
              <Button size="sm" disabled={busy || !picked[i.name]}
                onClick={() => answer(i.name, picked[i.name], true, got!.options.find((o) => o.id === picked[i.name])!.name)}>It is this one</Button>
              {allowNone && kind === "machine" && <Button size="sm" variant="ghost" disabled={busy} onClick={() => none(i.name)}>None of them</Button>}
            </>
          )}
        </div>
      ))}
      {error != null && <ErrorNotice error={error} />}
    </section>
  );
}
