"use client";
/** Brief 347: three plain choices about one machine, the answer in a sentence with its range and what it rests on,
 *  up to three tries side by side, and one kept as an improvement project. A planning estimate; nothing is sent. */
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, CardHeader, Field, Input, Select, cx } from "@/components/ui/primitives";
import { Needs } from "@/features/write-access/needs";
import { API_CONFIGURED } from "@/lib/api";
import { useT } from "@/lib/i18n/use-locale";
import { keepTry, tryChange } from "./try-api";
import {
  DEFAULT_AMOUNT, KINDS, MAX_TRIES, basisText, changeWords, checkText, holderText, noteText, parseAmount, sentence,
} from "./try-logic";
import type { TryKind, TryNote, TryOut } from "./try-types";
import type { LineModel, StopMode } from "./types";

const stopKey = (m: StopMode) => m.reason_code ?? m.label;
function findStop(stops: StopMode[], reason: string | null): string {
  const want = reason?.trim().toLowerCase();
  const hit = want ? stops.find((m) => stopKey(m).toLowerCase() === want || m.label.toLowerCase() === want) : null;
  return hit ? stopKey(hit) : reason && !stops.length ? reason : stops[0] ? stopKey(stops[0]) : "";
}

function Notes({ title, group, notes }: { title: string; group: "missing" | "assumed"; notes: TryNote[] }) {
  const { t, locale } = useT();
  if (!notes.length) return null;
  return (
    <div>
      <h4 className="text-xs font-semibold text-ink">{title}</h4>
      <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-ink-muted">
        {notes.map((n, i) => <li key={`${n.code}-${i}`}>{noteText(locale, t, group, n)}</li>)}
      </ul>
    </div>
  );
}

function Keep({ lineId, a }: { lineId: string; a: TryOut }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [owner, setOwner] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (done) {
    return <Link className="inline-flex min-h-11 items-center text-sm font-semibold text-ink underline underline-offset-2"
      href={`/projects/${encodeURIComponent(done)}`}>{t("try_change.kept")}</Link>;
  }
  const save = async () => {
    setBusy(true); setError(null);
    try { setDone((await keepTry(lineId, a, title.trim(), owner.trim())).project_id); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  return (
    <Needs action="projects.edit">
      {!open ? (
        <Button className="min-h-11 w-full" onClick={() => { setTitle(changeWords(t, a).slice(0, 200)); setOpen(true); }}>
          {t("try_change.keep")}
        </Button>
      ) : (
        <div className="space-y-2">
          <Field label={t("try_change.keep_title")}><Input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} className="min-h-11 w-full" /></Field>
          <Field label={t("try_change.keep_owner")}><Input value={owner} maxLength={120} onChange={(e) => setOwner(e.target.value)} className="min-h-11 w-full" /></Field>
          <Button variant="primary" className="min-h-11 w-full" disabled={busy || !title.trim() || !owner.trim()} onClick={save}>
            {t("try_change.keep_save")}
          </Button>
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        </div>
      )}
    </Needs>
  );
}

function TryCard({ lineId, a, onRemove }: { lineId: string; a: TryOut; onRemove: () => void }) {
  const { t, locale } = useT();
  const check = checkText(locale, t, a);
  const holder = holderText(t, a);
  return (
    <Card data-try={a.kind} className="flex min-w-0 flex-col gap-3 p-4">
      <p data-testid="try-answer" className="text-base font-semibold text-ink">{sentence(locale, t, a)}</p>
      {holder && <p data-testid="try-holder" className="text-sm text-ink">{holder}</p>}
      <div>
        <h4 className="text-xs font-semibold text-ink">{t("try_change.rests_on")}</h4>
        <ul data-testid="try-basis" className="mt-1 space-y-1 text-xs text-ink-muted">
          {basisText(locale, t, a).map((line) => <li key={line}>{line}</li>)}
        </ul>
      </div>
      <Notes title={t("try_change.assumed_title")} group="assumed" notes={a.assumed} />
      {check && <p className={cx("text-xs", check.ok ? "text-ink-muted" : "font-semibold text-danger")}>{check.text}</p>}
      <div className="mt-auto space-y-2">
        <Keep lineId={lineId} a={a} />
        <Button variant="ghost" className="min-h-11" onClick={onRemove}>{t("try_change.remove")}</Button>
      </div>
    </Card>
  );
}

export function TryPanel({ lineId, model, initialMachine, initialReason }: {
  lineId: string; model: LineModel; initialMachine: string | null; initialReason: string | null;
}) {
  const { t } = useT();
  const known = model.stations.find((s) => s.key === initialMachine);
  const first = known ?? model.stations.find((s) => s.stops.length) ?? model.stations[0];
  const [machine, setMachine] = useState(first?.key ?? "");
  const [reason, setReason] = useState(() => findStop(first?.stops ?? [], initialReason));
  const [kind, setKind] = useState<TryKind>("fewer_stops");
  const [amount, setAmount] = useState<string>(String(DEFAULT_AMOUNT.fewer_stops));
  const [tries, setTries] = useState<{ id: number; a: TryOut }[]>([]);
  const [short, setShort] = useState<TryOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [serial, setSerial] = useState(0);
  const station = model.stations.find((s) => s.key === machine);
  const stops = station?.stops ?? [];
  const full = tries.length >= MAX_TRIES;

  if (!first) return null;
  const run = async () => {
    const n = parseAmount(kind, amount);
    if (n == null) { setError(t("try_change.bad_amount")); return; }
    setBusy(true); setError(null); setShort(null);
    try {
      const a = await tryChange(lineId, { machine_id: machine, kind, reason: reason || null, days: 30,
        percent: kind === "more_buffer" ? 50 : n, parts: kind === "more_buffer" ? n : 500 });
      if (!a.ready) setShort(a);
      else { setTries((all) => [...all, { id: serial, a }].slice(0, MAX_TRIES)); setSerial(serial + 1); }
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  return (
    <section aria-label={t("try_change.title")} className="space-y-4">
      <Card>
        <CardHeader title={t("try_change.title")} subtitle={t("try_change.intro")}
          actions={<div className="flex flex-wrap gap-2"><Badge tone="info">{t("try_change.planning")}</Badge>
            {!API_CONFIGURED && <Badge tone="info">{t("try_change.sample")}</Badge>}</div>} />
        <div className="space-y-4 px-4 py-4">
          {initialMachine && !known && <p role="status" className="text-sm font-semibold text-ink">{t("try_change.not_in_model")}</p>}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label={t("try_change.machine")}>
              <Select className="min-h-11 w-full" value={machine} onChange={(e) => {
                setMachine(e.target.value); setShort(null);
                setReason(findStop(model.stations.find((s) => s.key === e.target.value)?.stops ?? [], null));
              }}>
                {model.stations.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
              </Select>
            </Field>
            <Field label={t("try_change.stop")}>
              <Select className="min-h-11 w-full" value={reason} onChange={(e) => { setReason(e.target.value); setShort(null); }}>
                {!stops.length && <option value={reason}>{t("try_change.no_stops_listed")}</option>}
                {stops.map((m) => <option key={m.label} value={stopKey(m)}>{m.label}</option>)}
              </Select>
            </Field>
          </div>
          <fieldset>
            <legend className="mb-1 text-xs font-medium text-ink">{t("try_change.choose")}</legend>
            <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
              {KINDS.map((k) => (
                <label key={k} className={cx("flex min-h-11 cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm",
                  kind === k ? "border-accent bg-accent-soft font-semibold text-ink" : "border-line text-ink")}>
                  <input type="radio" name="try-kind" checked={kind === k}
                    onChange={() => { setKind(k); setAmount(String(DEFAULT_AMOUNT[k])); setError(null); }} />
                  {t(`try_change.choice.${k}`)}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="flex flex-wrap items-end gap-3">
            <Field label={t(kind === "more_buffer" ? "try_change.amount.parts" : "try_change.amount.percent")}>
              <Input type="number" inputMode="numeric" min={1} value={amount} onChange={(e) => setAmount(e.target.value)} className="min-h-11 w-full" />
            </Field>
            <Button variant="primary" className="min-h-11" disabled={busy || full || !machine} onClick={run}>
              {busy ? t("try_change.running") : t("try_change.run")}
            </Button>
          </div>
          {full && <p role="status" className="text-sm text-ink-muted">{t("try_change.full_up")}</p>}
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
          {short && (
            <div role="status" data-testid="try-short" className="space-y-2 rounded-md border border-line-strong bg-surface-sunken px-3 py-3">
              <p className="text-sm font-semibold text-ink">{t("try_change.no_number")}: {changeWords(t, short)}</p>
              <Notes title="" group="missing" notes={short.missing} />
            </div>
          )}
        </div>
      </Card>
      {tries.length > 0 && (
        <div>
          <h2 className="mb-2 text-sm font-semibold text-ink">{t("try_change.tries")}</h2>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
            {tries.map(({ id, a }) => <TryCard key={id} lineId={lineId} a={a} onRemove={() => setTries((all) => all.filter((x) => x.id !== id))} />)}
          </div>
        </div>
      )}
    </section>
  );
}
