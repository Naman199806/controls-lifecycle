"use client";
/** /before-visit (brief 378): the shop's questions and the answer. Nothing is sent or stored; the rules are in ./rules. */
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { Button, ButtonLink, Card, Field, Input, Select } from "@/components/ui/primitives";
import { useBeforeVisitT } from "@/lib/i18n/beforevisit";
import type { Translate } from "@/lib/i18n/locale";
import { decide, EMPTY, missing, type Answers, type Cite, type Line, type Outcome } from "./rules";
import { VisitShell } from "./shell";

const MAKERS = ["rockwell", "siemens", "mitsubishi", "other", "unsure"] as const;
const SERVERS = ["opcua", "mqtt", "none", "unsure"] as const;
const YES_NO = ["yes", "no", "unsure"] as const;
const TONE = { can: "text-success", can_if: "text-warning", cannot: "text-danger", ask: "text-ink" } as const;

/** Company names, the same in every language. */
const MAKER_NAMES: Partial<Record<string, string>> = { rockwell: "Rockwell / Allen-Bradley", siemens: "Siemens", mitsubishi: "Mitsubishi Electric" };
const QUESTIONS = ["maker", "model", "server", "port", "approver", "pc", "counter"] as const;

/** The option words of one question. */
function options(t: Translate, q: keyof Answers): [string, string][] {
  const word = (v: string) => (v === "unsure" ? t("beforevisit.unsure") : t(`beforevisit.${q}_${v}`));
  if (q === "maker") return MAKERS.map((v) => [v, MAKER_NAMES[v] ?? word(v)]);
  if (q === "server") return SERVERS.map((v) => [v, word(v)]);
  return YES_NO.map((v) => [v, v === "unsure" ? t("beforevisit.unsure") : t(`beforevisit.${v}`)]);
}

function said(t: Translate, a: Answers, q: keyof Answers): string {
  if (q === "model" || q === "approver") return a[q].trim() || "-";
  return options(t, q).find(([v]) => v === a[q])?.[1] ?? "-";
}

/** The answer as plain text, for a message or an email. */
export function asText(t: Translate, a: Answers, o: Outcome): string {
  const part = (title: string, lines: Line[]) => (lines.length ? [``, title, ...lines.map((l) => `- ${t(`beforevisit.${l.key}`)}`)] : []);
  return [
    `${t("beforevisit.title")}: ${t(`beforevisit.verdict_${o.verdict}`)}`,
    ...(o.note ? [t(`beforevisit.${o.note.key}`)] : []),
    ...(o.route ? [t(`beforevisit.route_${o.route}`)] : []),
    ...part(t("beforevisit.conditions"), o.conditions),
    ...part(t("beforevisit.switch_on"), o.switchOn),
    ...part(t("beforevisit.cannot"), o.cannot),
    ``, t("beforevisit.answers_title"),
    ...QUESTIONS.map((q) => `${t(`beforevisit.q_${q}`)} ${said(t, a, q)}`),
  ].join("\n");
}

function Lines({ title, lines, t }: { title: string; lines: Line[]; t: Translate }) {
  if (!lines.length) return null;
  return (
    <section>
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-ink">
        {lines.map((l) => <li key={l.key}>{t(`beforevisit.${l.key}`)}</li>)}
      </ul>
    </section>
  );
}

function sources(o: Outcome): string[] {
  const cites: Cite[] = [...o.switchOn, ...o.conditions, ...o.cannot, ...(o.note ? [o.note] : [])].map((l) => l.cite);
  return [...new Set(cites.map((c) => `${c.doc}: ${c.heading}`))];
}

function Answer({ answers, photo }: { answers: Answers; photo: string | null }) {
  const { t } = useBeforeVisitT();
  const [copied, setCopied] = useState<"copied" | "copy_failed" | null>(null);
  const o = decide(answers);
  async function copy() {
    try { await navigator.clipboard.writeText(asText(t, answers, o)); setCopied("copied"); }
    catch { setCopied("copy_failed"); }
  }
  return (
    <Card>
      <div className="space-y-3 p-4" role="region" aria-label={t("beforevisit.result")}>
        <h2 className={`text-xl font-semibold ${TONE[o.verdict]}`}>{t(`beforevisit.verdict_${o.verdict}`)}</h2>
        {o.note && <p className="text-sm text-ink">{t(`beforevisit.${o.note.key}`)}</p>}
        {o.route && <p className="text-sm text-ink"><span className="font-semibold">{t("beforevisit.route")}: </span>{t(`beforevisit.route_${o.route}`)}</p>}
        <Lines t={t} title={t("beforevisit.conditions")} lines={o.conditions} />
        <Lines t={t} title={t("beforevisit.switch_on")} lines={o.switchOn} />
        <Lines t={t} title={t("beforevisit.cannot")} lines={o.cannot} />
        <p className="text-sm text-ink-muted">{t("beforevisit.verdict_caveat")}</p>
        <p className="text-xs text-ink-muted">{t("beforevisit.sources")}: {sources(o).join("; ")}</p>
        <div className="hidden space-y-1 text-sm text-ink print:block">
          <h3 className="font-semibold">{t("beforevisit.answers_title")}</h3>
          {QUESTIONS.map((q) => <p key={q}>{t(`beforevisit.q_${q}`)} <strong>{said(t, answers, q)}</strong></p>)}
          {/* eslint-disable-next-line @next/next/no-img-element -- a local object URL, never uploaded */}
          {photo && <img src={photo} alt={t("beforevisit.photo_alt")} className="max-h-64" />}
        </div>
        <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3 print:hidden">
          <span className="w-full text-sm font-semibold text-ink">{t("beforevisit.send")}</span>
          <Button className="h-11" onClick={copy}>{t("beforevisit.copy")}</Button>
          <Button className="h-11" onClick={() => window.print()}>{t("beforevisit.print")}</Button>
          {copied && <p role="status" className="text-sm text-ink-muted">{t(`beforevisit.${copied}`)}</p>}
        </div>
      </div>
    </Card>
  );
}

export function BeforeVisitPage() {
  const { t } = useBeforeVisitT();
  const [a, setA] = useState<Answers>(EMPTY);
  const [photo, setPhoto] = useState<string | null>(null);
  const [shown, setShown] = useState(false);
  const [asked, setAsked] = useState(false);
  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo); }, [photo]);
  const set = (k: keyof Answers, v: string) => setA((old) => ({ ...old, [k]: v }));
  const left = missing(a);

  function submit(e: FormEvent) {
    e.preventDefault();
    setAsked(true);
    setShown(left.length === 0);
  }

  const choice = (q: "maker" | "server" | "port" | "pc" | "counter") => (
    <Field label={t(`beforevisit.q_${q}`)}>
      <Select className="h-11 w-full" name={q} value={a[q]} onChange={(e) => set(q, e.target.value)} aria-invalid={asked && !a[q] ? true : undefined}>
        <option value="">{t("beforevisit.choose")}</option>
        {options(t, q).map(([v, words]) => <option key={v} value={v}>{words}</option>)}
      </Select>
    </Field>
  );

  return (
    <VisitShell title={t("beforevisit.title")}>
      <p className="text-sm text-ink-muted print:hidden">{t("beforevisit.intro")}</p>
      <Card className="print:hidden">
        <form className="space-y-4 p-4" onSubmit={submit} noValidate>
          {choice("maker")}
          <Field label={t("beforevisit.q_model")} hint={t("beforevisit.model_hint")}>
            <Input className="h-11 w-full" name="model" maxLength={80} autoComplete="off" value={a.model} onChange={(e) => set("model", e.target.value)} />
          </Field>
          <Field label={t("beforevisit.photo")} hint={t("beforevisit.photo_hint")}>
            <input type="file" accept="image/*" className="block w-full text-sm text-ink"
              onChange={(e) => { const f = e.target.files?.[0]; setPhoto(f ? URL.createObjectURL(f) : null); }} />
          </Field>
          {/* eslint-disable-next-line @next/next/no-img-element -- a local object URL, never uploaded */}
          {photo && <img src={photo} alt={t("beforevisit.photo_alt")} className="max-h-48 rounded-md border border-line" />}
          {choice("server")}
          {choice("port")}
          <Field label={t("beforevisit.q_approver")}>
            <Input className="h-11 w-full" name="approver" maxLength={120} autoComplete="off" value={a.approver} onChange={(e) => set("approver", e.target.value)} />
          </Field>
          {choice("pc")}
          {choice("counter")}
          {asked && left.length > 0 && <p role="alert" className="text-sm text-danger">{t("beforevisit.missing")}</p>}
          <Button type="submit" variant="primary" className="h-12 w-full sm:w-auto">{t("beforevisit.show")}</Button>
          <p className="text-xs text-ink-muted">{t("beforevisit.privacy")}</p>
        </form>
      </Card>
      {shown && left.length === 0 && <Answer answers={a} photo={photo} />}
      <Card className="print:hidden">
        <div className="space-y-2 p-4">
          <h2 className="text-sm font-semibold text-ink">{t("beforevisit.laptop")}</h2>
          <p className="text-sm text-ink-muted">{t("beforevisit.laptop_text")}</p>
          <p><code className="break-all text-sm text-ink">collector.exe reach 192.168.0.10</code></p>
          <ButtonLink href="/before-visit/list" className="h-11">{t("beforevisit.list_link")}</ButtonLink>
        </div>
      </Card>
    </VisitShell>
  );
}

export function VisitListPage() {
  const { t } = useBeforeVisitT();
  const items = (prefix: string, n: number) => Array.from({ length: n }, (_, i) => t(`beforevisit.${prefix}_${i + 1}`));
  return (
    <VisitShell title={t("beforevisit.list_title")}>
      <Card className="print:border-0 print:shadow-none">
        <div className="space-y-4 p-4 text-sm text-ink print:space-y-2 print:p-0 print:text-xs print:leading-tight">
          <section>
            <h2 className="font-semibold">{t("beforevisit.bring")}</h2>
            <ul className="mt-1 list-disc pl-5">{items("bring", 4).map((w) => <li key={w}>{w}</li>)}</ul>
          </section>
          <section>
            <h2 className="font-semibold">{t("beforevisit.order")}</h2>
            <ol className="mt-1 list-decimal pl-5">{items("order", 7).map((w) => <li key={w}>{w}</li>)}</ol>
          </section>
          <section>
            <h2 className="font-semibold">{t("beforevisit.owner")}</h2>
            <ul className="mt-1 list-disc pl-5">
              {["read", "stored", "kept", "removed"].map((k) => <li key={k}>{t(`beforevisit.owner_${k}`)}</li>)}
            </ul>
          </section>
        </div>
      </Card>
      <div className="flex flex-wrap gap-2 print:hidden">
        <Button variant="primary" className="h-11" onClick={() => window.print()}>{t("beforevisit.print")}</Button>
        <Link className="inline-flex min-h-11 items-center text-sm text-accent-strong hover:underline" href="/before-visit">{t("beforevisit.list_back")}</Link>
      </div>
    </VisitShell>
  );
}
