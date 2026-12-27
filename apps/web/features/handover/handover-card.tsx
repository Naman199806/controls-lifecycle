"use client";
/** One handover, phone first (brief 289): the summary, then what matters in reading order, each line linked to its
 *  source. The outgoing lead adds a note (typed or spoken), signs; the incoming lead acknowledges. Fixed rules picked
 *  the lines; no AI wrote any of this. */
import { translator } from "@/lib/i18n";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { CarryBlock } from "@/features/carry/carry-block";
import type { Carry } from "@/features/carry/types";
import { NotReadNotice } from "@/features/kpis/gap-notice";
import { canRecognize, listen, type Listening } from "@/features/voice/speech";
import { useT } from "@/lib/i18n/use-locale";
import { acknowledgeHandover, getHandoverText, saveNotes, signHandover } from "./api";
import { canAcknowledge, canSign, groupItems, statusText, windowText } from "./logic";
import type { Handover } from "./types";

export function HandoverCard({ h, onChange, only }: { h: Handover; onChange: (h: Handover) => void; only?: string | null }) {
  const { t, locale } = useT();
  const [note, setNote] = useState(h.lead_note ?? "");
  const [voice, setVoice] = useState(h.voice_note ?? "");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [copied, setCopied] = useState(false);
  const [heard, setHeard] = useState<string | null>(null);
  const rec = useRef<Listening | null>(null);
  const [carry, setCarry] = useState<Carry | null>(null);
  const needsSafety = h.can_sign && !!carry && !carry.safety.answered;
  useEffect(() => () => rec.current?.abort(), []);

  async function run(f: () => Promise<Handover>) {
    setBusy(true);
    setError(null);
    try { onChange(await f()); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  const speak = () => {
    if (heard !== null) { rec.current?.stop(); return; }
    setHeard("");
    rec.current = listen(locale === "es" ? "es-US" : "en-US", {
      onPartial: setHeard,
      onFinal: (said) => { setHeard(null); if (said) setVoice((v) => (v ? `${v} ${said}` : said)); },
      onError: () => setHeard(null),
    });
    if (!rec.current) setHeard(null);
  };
  async function copyText() {
    setError(null);
    try { await navigator.clipboard.writeText(await getHandoverText(h.id)); setCopied(true); } catch (e) { setError(e); }
  }
  const groups = groupItems(h.items, t);

  return (
    <article aria-label={t("handover.article", { shift: h.shift_name })} className="space-y-4">
      <Card>
        <CardHeader title={t("handover.shift", { shift: h.shift_name })} subtitle={windowText(h, t, locale)} actions={<Badge tone={h.status === "acknowledged" ? "success" : h.status === "signed" ? "accent" : "neutral"}>{statusText(h.status, t)}</Badge>} />
        {only && <p className="px-4 pt-3 text-sm font-semibold text-ink-muted">{t("area.handover_summary")}</p>}
        <p className="px-4 py-3 text-base text-ink">{h.summary}</p>
      </Card>

      <NotReadNotice value={h.not_read} />
      <CarryBlock kind="handover" id={h.id} signed={h.status !== "draft"} onView={setCarry} />

      {only && <h2 className="px-1 text-base font-semibold text-ink" data-testid="handover-scope">{only}</h2>}
      {groups.length === 0 && <p className="rounded-md border border-line bg-surface px-4 py-3 text-sm text-ink-muted">{t(only ? "area.nothing" : "handover.nothing")}</p>}
      {groups.map((g) => (
        <Card key={g.kind} aria-label={g.title}>
          <CardHeader title={g.title} />
          <ul className="divide-y divide-line">
            {g.items.map((i) => (
              <li key={`${i.source_kind}-${i.source_id}`}>
                <Link href={i.href} className="flex min-h-11 items-center justify-between gap-3 px-4 py-2 text-sm text-ink hover:bg-surface-sunken">
                  <span className="min-w-0 break-words">{i.text}</span>
                  {i.safety && <Badge tone="danger">{t("handover.safety")}</Badge>}
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      ))}
      <p className="px-1 text-xs text-ink-muted">{h.rule === translator("en")("handover.rule") ? t("handover.rule") : h.rule}</p>
      <Button className="min-h-11 w-full sm:w-auto" onClick={copyText}>{t(copied ? "handover.copied" : "handover.copy")}</Button>

      <Card>
        <CardHeader title={t("handover.note_title")} />
        <div className="space-y-3 px-4 py-3">
          {h.can_edit ? (
            <>
              <Field label={t("handover.note_label")}>
                <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={4000}
                  className="w-full rounded-md border border-line bg-surface px-3 py-2 text-base text-ink" />
              </Field>
              <Field label={t("handover.spoken_label")} hint={t(canRecognize() ? "handover.spoken_hint" : "handover.no_voice")}>
                <textarea value={heard ?? voice} onChange={(e) => setVoice(e.target.value)} rows={2} maxLength={4000} readOnly={heard !== null}
                  className="w-full rounded-md border border-line bg-surface px-3 py-2 text-base text-ink" />
              </Field>
              <div className="flex flex-wrap gap-2">
                {canRecognize() && <Button className="min-h-11" onClick={speak} aria-pressed={heard !== null}>{t(heard !== null ? "handover.stop" : "handover.record")}</Button>}
                <Button className="min-h-11" disabled={busy} onClick={() => run(() => saveNotes(h.id, { lead_note: note, voice_note: voice }))}>{t("handover.save_notes")}</Button>
              </div>
            </>
          ) : (
            <>
              <p className="text-sm text-ink">{h.lead_note ?? t("handover.no_note")}</p>
              {h.voice_note && <p className="text-sm text-ink-muted">{t("handover.spoken", { text: h.voice_note })}</p>}
            </>
          )}
        </div>
      </Card>

      {only && (h.can_sign || h.can_acknowledge) && <p className="px-1 text-sm text-ink-muted">{t("area.shift_note")}</p>}
      {!only && (h.can_sign || h.can_acknowledge) && (
        <Card>
          <CardHeader title={t(h.can_sign ? "handover.sign_title" : "handover.take_title")} subtitle={h.can_sign ? t("handover.sign_sub") : t("handover.signed_by", { name: h.signed_name ?? t("handover.outgoing") })} />
          <div className="space-y-3 px-4 py-3">
            <Field label={t("run.name")}><Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoComplete="name" className="h-11" /></Field>
            {needsSafety && <p className="text-sm font-semibold text-ink">{t("carry.sign_needs_safety")}</p>}
            {h.can_sign
              ? <Button variant="primary" className="min-h-11 w-full" disabled={busy || needsSafety || !canSign(h, name)} onClick={() => run(() => signHandover(h.id, name.trim()))}>{t("handover.sign")}</Button>
              : <Button variant="primary" className="min-h-11 w-full" disabled={busy || !canAcknowledge(h, name)} onClick={() => run(() => acknowledgeHandover(h.id, name.trim()))}>{t("handover.ack")}</Button>}
          </div>
        </Card>
      )}
      {h.status !== "draft" && (
        <p role="status" className="px-1 text-sm text-ink-muted">
          {h.acknowledged_name ? t("handover.done_ack", { name: h.signed_name ?? "", ack: h.acknowledged_name }) : t("handover.done_open", { name: h.signed_name ?? "" })}
        </p>
      )}
      {error != null && <ErrorNotice error={error} />}
    </article>
  );
}
