"use client";
/** The top of a handover (brief 359): safety (always first, never blank), at most three things for the first hour,
 *  temporary repairs, everything still open with how long it has been carried, and the repairs saved this shift. A
 *  signed handover shows what it was signed with. */
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { useT } from "@/lib/i18n/use-locale";
import { useYourName } from "../machine-record/use-your-name";
import { useSnapshot } from "../offline/use-snapshot";
import { useLoad } from "../plants/use-load";
import { getCarry, putCarry } from "./api";
import { CloseRepair } from "./close-form";
import { carriedText, named, pickList, safetyWords } from "./logic";
import { RepairAnswer } from "./repair-answer";
import type { Carry, CarryIn, CarryItem, HandoverKind } from "./types";

const MAX = 3;

function Row({ i, children }: { i: CarryItem; children?: ReactNode }) {
  const { t, locale } = useT();
  return (
    <li className="space-y-1 px-4 py-2 text-sm">
      <Link href={i.href} className="block break-words text-ink underline-offset-2 hover:underline">{named(i)}</Link>
      <p className="text-ink-muted">{carriedText(i.carried, t, locale)}</p>
      {children}
    </li>
  );
}

export function CarryBlock({ kind, id, signed, version, onSafetyNone, onView }: {
  kind: HandoverKind; id: string; signed: boolean;
  /** Changes when the page around it changed something the carry shows (the report's safety count). */
  version?: string | number | null;
  /** The shift report keeps its safety answer in its own count: how to say "none reported" there. */
  onSafetyNone?: () => Promise<void>;
  onView?: (c: Carry) => void;
}) {
  const { t } = useT();
  const got = useLoad(() => getCarry(kind, id, signed), [kind, id, signed, version]);
  const [changed, setChanged] = useState<Carry | null>(null);
  const fresh = changed && changed.handover_id === id && changed.signed === signed ? changed : got.data;
  const c = useSnapshot<Carry>(`carry:${kind}:${id}`, fresh).data;
  useEffect(() => { if (c) onView?.(c); }, [c, onView]);
  const [name, setName] = useYourName();
  const [note, setNote] = useState("");
  const [picking, setPicking] = useState<Record<string, string> | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const reload = () => { setChanged(null); got.reload(); };

  async function save(body: CarryIn) {
    setBusy(true); setError(null);
    try { setChanged(await putCarry(kind, id, { your_name: name, ...body })); setPicking(null); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }

  if (!c) return got.error != null ? <ErrorNotice error={got.error} /> : <p role="status" className="text-sm text-ink-muted">{t("carry.loading")}</p>;
  if (!c.recorded) return <p className="rounded-md border border-line bg-surface px-4 py-3 text-sm text-ink-muted">{t("carry.not_recorded")}</p>;
  const chosen = picking ?? Object.fromEntries(c.picks.map((p) => [p.ref, p.who]));
  const count = Object.keys(chosen).length;

  return (
    <div className="space-y-4" data-testid="carry">
      {!API_CONFIGURED && <Badge tone="info">{t("carry.sample")}</Badge>}
      {error != null && <ErrorNotice error={error} />}
      <Card aria-label={t("carry.safety")} className="break-inside-avoid">
        <CardHeader title={t("carry.safety")} />
        <p className="px-4 py-3 text-base font-semibold text-ink" data-testid="safety-answer">{safetyWords(c, t)}
          {c.safety.name && <span className="font-normal text-ink-muted"> · {c.safety.name}</span>}</p>
        {c.safety.items.length > 0 && <ul className="divide-y divide-line border-t border-line">{c.safety.items.map((i) => <Row key={i.ref} i={i} />)}</ul>}
        {c.can_edit && (
          <div className="space-y-2 border-t border-line px-4 py-3 print:hidden">
            {kind === "report" ? (onSafetyNone && !c.safety.answered && (
              <Button className="min-h-11" disabled={busy} onClick={() => { setBusy(true); void onSafetyNone().then(reload, setError).finally(() => setBusy(false)); }}>{t("carry.choose_none")}</Button>
            )) : (
              <>
                <Button className="min-h-11" aria-pressed={c.safety.answered && c.safety.none} disabled={busy} onClick={() => void save({ safety: { none: true } })}>{t("carry.choose_none")}</Button>
                <Field label={t("carry.report_safety")}><Input className="h-11" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} /></Field>
                <Button className="min-h-11" disabled={busy || !note.trim()} onClick={() => void save({ safety: { none: false, note: note.trim() } })}>{t("carry.save_safety")}</Button>
              </>
            )}
          </div>
        )}
      </Card>

      <Card aria-label={t("carry.first_hour")} className="break-inside-avoid">
        <CardHeader title={t("carry.first_hour")} subtitle={t("carry.rule")} />
        {c.picks.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">{t("carry.no_picks")}</p> : (
          <ol className="list-decimal space-y-1 py-3 pl-9 pr-4 text-sm text-ink" data-testid="picks">
            {c.picks.map((p) => <li key={p.ref}>{p.text} <span className="font-semibold">· {p.who}</span></li>)}
          </ol>
        )}
        {c.can_edit && (
          <details className="border-t border-line px-4 py-2 print:hidden">
            <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold text-ink">{t("carry.pick")}</summary>
            <ul className="space-y-2 pb-2">
              {pickList(c).map(({ item, why }) => {
                const on = item.ref in chosen;
                return (
                  <li key={item.ref} className="text-sm">
                    <label className="flex min-h-11 items-center gap-2">
                      <input type="checkbox" className="size-5" checked={on} disabled={!on && count >= MAX}
                        onChange={() => { const next = { ...chosen }; if (on) delete next[item.ref]; else next[item.ref] = ""; setPicking(next); }} />
                      <span className="min-w-0 break-words text-ink">{named(item)}</span>
                      {why && <Badge tone={why === "safety" ? "danger" : "accent"}>{t(`carry.why_${why}`)}</Badge>}
                    </label>
                    {on && <Field label={t("carry.who")}><Input className="h-11" value={chosen[item.ref]} maxLength={120}
                      onChange={(e) => setPicking({ ...chosen, [item.ref]: e.target.value })} /></Field>}
                  </li>
                );
              })}
            </ul>
            <Button variant="primary" className="mb-2 min-h-11" disabled={busy || picking === null || Object.values(chosen).some((w) => !w.trim())}
              onClick={() => void save({ picks: Object.entries(chosen).map(([ref, who]) => ({ ref, who: who.trim() })) })}>{t("carry.save_picks")}</Button>
          </details>
        )}
      </Card>

      {c.temporary.length > 0 && (
        <Card aria-label={t("carry.temporary_title")}>
          <CardHeader title={t("carry.temporary_title")} />
          <ul className="divide-y divide-line">
            {c.temporary.map((i) => <Row key={i.ref} i={i}>{!signed && i.repair_id && <CloseRepair repairId={i.repair_id} onClosed={reload} />}</Row>)}
          </ul>
        </Card>
      )}
      <Card aria-label={t("carry.open_title")}>
        <CardHeader title={t("carry.open_title")} />
        {c.open.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">{t("carry.none")}</p>
          : <ul className="divide-y divide-line">{c.open.map((i) => <Row key={i.ref} i={i} />)}</ul>}
      </Card>
      {c.repairs.length > 0 && (
        <Card aria-label={t("carry.repairs_title")}>
          <CardHeader title={t("carry.repairs_title")} />
          <ul className="divide-y divide-line">
            {c.repairs.map((f) => (
              <li key={`${f.source_kind}:${f.source_id}`} className="space-y-1 px-4 py-2 text-sm">
                <Link href={f.href} className="block break-words text-ink underline-offset-2 hover:underline">{named({ machine_name: f.machine_name, text: f.text })}</Link>
                {signed ? <Badge tone={f.answer === "temporary" ? "danger" : "neutral"}>{t(f.answer === "temporary" ? "carry.temporary_repair" : f.answer === "lasting" ? "carry.lasting_fix" : "carry.not_said")}</Badge>
                  : <RepairAnswer kind={f.source_kind} id={f.source_id} answer={f.answer ?? null} onChange={reload} />}
              </li>
            ))}
          </ul>
        </Card>
      )}
      {!name && c.can_edit && kind === "handover" && (
        <div className="print:hidden"><Field label={t("run.name")}><Input className="h-11" value={name} maxLength={120} autoComplete="name" onChange={(e) => setName(e.target.value)} /></Field></div>
      )}
    </div>
  );
}
