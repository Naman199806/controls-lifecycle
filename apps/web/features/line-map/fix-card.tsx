"use client";
/** Fix it from the map (brief 344): what fixed it last time, the part and where it is, what to do first from an approved
 *  source, "I'm on it", closing with the cause, and asking when nothing is on record. The words typed stay on the device
 *  until saved, also when the machine starts again. Nothing here restarts a machine or changes a stock count. */
import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Badge, Button, cx, Input } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { API_CONFIGURED } from "@/lib/api";
import { useT } from "@/lib/i18n/use-locale";
import { answerKey } from "../carry/logic";
import { useYourName } from "../machine-record/use-your-name";
import { dismissOffline, queueOffline, useOfflineQueue } from "../offline/device-queue";
import { ConflictError, isRetryable } from "../offline/queue";
import { hhmm } from "../offline/snapshot";
import { useDraft } from "../offline/use-draft";
import { useSnapshot } from "../offline/use-snapshot";
import { usePoll } from "../live/use-poll";
import { FloorWork } from "../write-access/needs";
import { getMachineQueue } from "../stop-reasons/api";
import { useReasonOutbox } from "../stop-reasons/reason-outbox";
import { useMe } from "../tickets/store";
import { canRecognize, listen, type Listening } from "../voice/speech";
import { getHelp, sender, type Help, type HelpHistory, type HelpStep } from "./help-api";
import { causeChips, EMPTY_DRAFT, helpItem, helpTarget, onItClaims, sendHelp, showCard, type Draft, type HelpOp } from "./help-logic";
import type { Hint } from "./help-mock";

const POLL_MS = 5_000;
const BIG = "min-h-14 w-full text-base";
const FIELD = "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-base text-ink focus-visible:outline-2 focus-visible:outline-focus";

const day = (iso: string, locale: string) => new Date(iso).toLocaleDateString(locale === "es" ? "es" : "en-GB", { day: "numeric", month: "short" });

function Part({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="border-t border-line py-2">
      <h3 className="font-semibold text-ink">{title}</h3>
      <div className="mt-1">{children}</div>
    </section>
  );
}

function Past({ h }: { h: HelpHistory }) {
  const { t, locale } = useT();
  return (
    <li data-testid="past-fix">
      <p className="font-medium">{h.what}</p>
      {h.source === "ticket" && <p><Badge tone={h.lasting === "temporary" && !h.closed ? "danger" : "neutral"}>{t(answerKey(h.lasting, h.closed))}</Badge></p>}
      <p className="text-xs text-ink-muted">
        {t("fixit.times", { n: h.times })}, {t("fixit.last_on", { date: day(h.last_at, locale) })}
        {h.times > 1 ? ` (${h.dates.map((d) => day(d, locale)).join(", ")})` : ""}. {t(h.source === "ticket" ? "fixit.from_ticket" : "fixit.from_reason")}
        {h.href && <> <Link className="underline" href={h.href}>{h.ticket_number ? `#${h.ticket_number}` : t("fixit.open_ticket")}</Link></>}
      </p>
    </li>
  );
}

function FirstStep({ step }: { step: HelpStep | null | undefined }) {
  const { t } = useT();
  if (!step) return <p className="text-ink-muted">{t("fixit.no_step")}</p>;
  const name = [step.name, step.page ? t("fixit.page", { n: step.page }) : null].filter(Boolean).join(", ");
  const from = `${t(`fixit.source_${step.source}`)}${name ? `: ${name}` : ""}`;
  return (
    <>
      <p className="font-medium">{step.text}</p>
      <p className="text-xs text-ink-muted">{step.href ? <Link className="underline" href={step.href}>{from}</Link> : from}</p>
    </>
  );
}

/** Words by voice where the browser has it; typing always works. */
function Speak({ onText }: { onText: (text: string) => void }) {
  const { t, locale } = useT();
  const [on, setOn] = useState(false);
  const [can, setCan] = useState(false);
  const live = useRef<Listening | null>(null);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- the browser is only known after mount
  useEffect(() => { setCan(canRecognize()); return () => live.current?.abort(); }, []);
  if (!can) return null;
  const start = () => {
    live.current = listen(locale === "es" ? "es-ES" : "en-US", {
      onPartial: () => {}, onError: () => setOn(false),
      onFinal: (text) => { setOn(false); if (text) onText(text); },
    });
    setOn(!!live.current);
  };
  return (
    <Button type="button" className="min-h-14 text-base" aria-pressed={on} onClick={on ? () => live.current?.stop() : start}>
      {t(on ? "fixit.stop_listening" : "fixit.speak")}
    </Button>
  );
}

export function FixCard({ machineId, lineId, hint, onStopped }: {
  machineId: string; lineId: string; hint: Hint;
  /** Told when the card is showing what to do first, so the machine's other card does not say it twice. */
  onStopped?: (stopped: boolean) => void;
}) {
  const { t, locale } = useT();
  const queue = useOfflineQueue();
  const reasons = useReasonOutbox();
  const me = useMe();
  const [typedName, setTypedName] = useYourName();
  const [askName, setAskName] = useState(false);
  const [draft, setDraft, clearDraft] = useDraft<Draft>(`fix:${machineId}`, EMPTY_DRAFT);
  const [turn, setTurn] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [said, setSaid] = useState<string | null>(null);
  const nameBox = useRef<HTMLInputElement>(null);

  const poll = usePoll(() => getHelp(machineId, hint), POLL_MS, [machineId, hint.stopped, hint.reason, turn, queue.sentAt]);
  const data = useSnapshot<Help>(`fix-card:${machineId}`, poll.data).data;
  const stopped = !!data?.stopped;
  const chips = usePoll(async () => {
    if (!draft.open) return null;
    const q = await getMachineQueue(machineId, hint.name, lineId).catch(() => null);
    const stop = q?.stops.find((s) => s.stop_id === draft.stopId) ?? q?.stops[0];
    return { suggested: stop?.suggestion ? { id: stop.suggestion.reason_id, label: stop.suggestion.text } : null, tiles: q?.tiles.slice(0, 4) };
  }, 60_000, [machineId, draft.open, draft.stopId]);
  // before it is drawn: otherwise both cards say what to do for a moment
  useLayoutEffect(() => { onStopped?.(stopped); }, [stopped, onStopped]);
  useEffect(() => { if (askName) nameBox.current?.focus(); }, [askName]);

  const mine = queue.items.filter((i) => i.target === helpTarget(machineId));
  const claim = onItClaims(data?.on_it ? [data.on_it] : [], mine)[0] ?? null;
  const name = (typedName || (API_CONFIGURED ? me.name : "")).trim();

  if (!data) return poll.error != null ? <ErrorNotice error={poll.error} /> : <p role="status" className="py-2 text-ink-muted">{t("fixit.loading")}</p>;
  if (!showCard({ stopped, claim: !!claim, draft })) return null;

  /** Send now; with no signal it waits on the device and is sent when the connection is back. */
  async function run(op: HelpOp, done: string): Promise<string | null> {
    const item = helpItem(op, `${hint.name}: ${t(`fixit.op_${op.op}`)}`);
    setBusy(true); setError(null); setSaid(null);
    try {
      await sendHelp(item, sender, { ranAgain: t("fixit.ran_again") });
      setSaid(done);
      if (op.op === "fix") clearDraft();
      setTurn((n) => n + 1);
      return item.id;
    } catch (e) {
      // Somebody got there first: the server's sentence, and the words stay in the form.
      if (e instanceof ConflictError) { setSaid(e.message); setTurn((n) => n + 1); }
      else if (!isRetryable(e)) setError(e);
      else {
        await queueOffline(item);
        setSaid(t("fixit.waiting"));
        if (op.op === "fix") clearDraft();
        return item.id;
      }
      return null;
    } finally { setBusy(false); }
  }
  const named = (go: () => void) => { if (name) { if (!typedName) setTypedName(name); go(); } else setAskName(true); };
  const set = (patch: Partial<Draft>) => setDraft({ ...draft, ...patch });
  const partsOf = (text: string) => text.split(/[,;\n]/).map((p) => p.trim()).filter(Boolean).slice(0, 12);

  async function save() {
    if (!draft.cause.trim() && !draft.fix.trim()) { setSaid(t("fixit.need_words")); return; }
    const reason = draft.reasonId;
    const stopId = draft.stopId;
    const sent = await run({ op: "fix", machineId, yourName: name, fix: { stop_id: stopId, cause: draft.cause.trim(), fix_text: draft.fix.trim(), parts: partsOf(draft.parts), lasting: draft.lasting ?? null } }, t("fixit.saved"));
    // The same choice is the stop's reason (brief 211), through its own retry-safe outbox.
    if (sent && reason && stopId && !stopId.startsWith("sample-")) {
      await reasons.add({
        client_id: sent, stop_id: stopId, segment: 0, reason_id: reason, reason_label: draft.cause.trim().slice(0, 200) || reason,
        note: draft.fix.trim().slice(0, 500) || null, photo_id: null, photo_ref: null, confirmed_suggestion: false, at: new Date().toISOString(), status: "waiting",
      });
    }
  }

  return (
    <FloorWork><div data-fix-card={machineId} className="text-sm text-ink">
      {!API_CONFIGURED && <Badge>{t("fixit.sample")}</Badge>}
      {!stopped && <p role="status" className="py-1 font-medium">{t("fixit.running_again")}</p>}
      {stopped && data.since && <p className="py-1">{t("fixit.since", { time: hhmm(data.since) })}</p>}
      {stopped && (
        <>
          <Part title={t("fixit.last_time")}>
            {data.history.length
              ? <ul className="space-y-2">{data.history.map((h) => <Past key={`${h.source}-${h.what}`} h={h} />)}</ul>
              : <p className="text-ink-muted">{t("fixit.no_history")}</p>}
          </Part>
          {data.parts.length > 0 && (
            <Part title={t("fixit.part")}>
              <ul className="space-y-1">
                {data.parts.map((p) => (
                  <li key={p.part}>
                    <span className="font-medium">{p.catalog_number}</span> {p.description}
                    <span className={cx("block", p.on_hand === 0 ? "font-semibold text-danger" : "text-ink-muted")}>
                      {p.on_hand == null ? t("fixit.not_listed") : p.on_hand === 0 ? t("fixit.none_on_hand") : t("fixit.on_hand", { n: p.on_hand })}
                      {p.bin ? `. ${t("fixit.bin", { bin: p.bin })}` : ""}{p.counted_at ? `. ${t("fixit.counted", { date: day(p.counted_at, locale) })}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </Part>
          )}
          <section aria-label="What to do" className="border-t border-line py-2">
            <h3 className="font-semibold text-ink">{t("fixit.first")}</h3>
            <div className="mt-1"><FirstStep step={data.first_step} /></div>
          </section>
          {!data.history.length && (
            <Part title={t("fixit.nothing_yet")}>
              <div className="space-y-2">
                {data.ask && (
                  <Button className={BIG} disabled={busy} onClick={() => named(() => void run({ op: "ask", machineId, yourName: name }, t("fixit.asked", { team: data.ask!.team })))}>
                    {t("fixit.ask", { team: data.ask.team })}{data.ask.person ? ` · ${data.ask.person}` : ""}
                  </Button>
                )}
                {data.manual && <Link className="block min-h-11 py-2 font-semibold underline" href={data.manual.href}>{t("fixit.manual", { n: data.manual.page })}</Link>}
              </div>
            </Part>
          )}
        </>
      )}
      <div className="space-y-2 border-t border-line py-2">
        {claim && <p role="status" data-testid="on-it" className="text-base font-semibold">{t("fixit.mark", { name: claim.user_name, time: hhmm(claim.taken_at) })}</p>}
        {askName && !name && (
          <label className="block">{t("fixit.your_name")}
            <Input ref={nameBox} className="min-h-14 w-full text-base" value={typedName} onChange={(e) => setTypedName(e.target.value)} />
          </label>
        )}
        {!claim && <Button variant="primary" className={BIG} disabled={busy} onClick={() => named(() => void run({ op: "take", machineId, yourName: name }, t("fixit.taken")))}>{t("fixit.on_it")}</Button>}
        {claim && (claim.mine || data.can_release) && (
          <Button className={BIG} disabled={busy} onClick={() => void run({ op: "release", machineId }, t("fixit.released"))}>{t(claim.mine ? "fixit.let_go" : "fixit.release")}</Button>
        )}
        {!draft.open && <Button className={BIG} onClick={() => named(() => set({ open: true, stopId: data.stop_id ?? null }))}>{t("fixit.close")}</Button>}
      </div>
      {draft.open && (
        <form aria-label={t("fixit.close")} className="space-y-2 border-t border-line py-2" onSubmit={(e) => { e.preventDefault(); named(() => void save()); }}>
          <div role="group" aria-label={t("fixit.pick_cause")} className="flex flex-wrap gap-2">
            {causeChips(data.history, chips.data ?? undefined).map((c) => (
              <Button type="button" key={c.text} className="min-h-14 text-base" variant={draft.cause === c.text ? "primary" : "secondary"}
                aria-pressed={draft.cause === c.text} onClick={() => set({ cause: c.text, reasonId: c.reasonId })}>{c.text}</Button>
            ))}
          </div>
          <label className="block">{t("fixit.cause")}
            <input className={FIELD} maxLength={300} value={draft.cause} onChange={(e) => set({ cause: e.target.value, reasonId: null })} />
          </label>
          <label className="block">{t("fixit.what_fixed")}
            <textarea className={FIELD} rows={3} maxLength={1000} value={draft.fix} onChange={(e) => set({ fix: e.target.value })} />
          </label>
          <Speak onText={(text) => set({ fix: `${draft.fix} ${text}`.trim().slice(0, 1000) })} />
          <label className="block">{t("fixit.parts_used")}
            <input className={FIELD} maxLength={600} value={draft.parts} onChange={(e) => set({ parts: e.target.value })} />
          </label>
          <fieldset>
            <legend>{t("carry.ask")}</legend>
            <div className="mt-1 flex gap-2">
              {(["lasting", "temporary"] as const).map((a) => (
                <Button type="button" key={a} className="min-h-14 flex-1 text-base" variant={draft.lasting === a ? "primary" : "secondary"}
                  aria-pressed={draft.lasting === a} onClick={() => set({ lasting: draft.lasting === a ? null : a })}>{t(`carry.${a}`)}</Button>
              ))}
            </div>
          </fieldset>
          <Button type="submit" variant="primary" className={BIG} disabled={busy}>{t("fixit.save")}</Button>
          <Button type="button" className={BIG} onClick={clearDraft}>{t("fixit.cancel")}</Button>
        </form>
      )}
      {said && <p role="status" className="font-medium">{said}</p>}
      {error != null && <ErrorNotice error={error} />}
      {mine.map((i) => (
        <div key={i.id} data-queued={i.status} className="mt-1 rounded-md bg-surface-sunken px-3 py-2">
          <p>{i.label}: {i.status === "waiting" ? t("fixit.waiting") : i.message}</p>
          {i.status !== "waiting" && <Button className="min-h-11" onClick={() => void dismissOffline(i.id)}>{t("fixit.dismiss")}</Button>}
        </div>
      ))}
    </div></FloorWork>
  );
}
