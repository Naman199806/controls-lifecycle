"use client";
/**
 * Data health for one line (brief 214). Order: the answer, the trust label per KPI, the signals with problems (since
 * when, minutes affected, where to fix), then every signal. Fixed rules; nothing is filled in; read-only toward the plant.
 */
import Link from "next/link";
import { Answer } from "@/components/ui/page-parts";
import { Badge, Card, CardHeader, EmptyState, Table, Td, Th } from "@/components/ui/primitives";
import {
  KPI_LABEL, KPI_ORDER, TRUST_LABEL, TRUST_TONE, affectedText, answerText, fixText, gapText, hhmm, minutesText, problemsFirst, sinceText,
} from "./logic";
import { TrustBadge } from "./trust-badge";
import type { DataQuality, Finding } from "./types";
import { RawKeptNote } from "../raw-kept/lazy";

const STATUS_TONE = { ok: "success", note: "neutral", problem: "accent" } as const;
const STATUS_TEXT = { ok: "Clean", note: "Handled", problem: "Problem" } as const;

function FixLink({ f }: { f: Finding }) {
  const text = fixText(f.fix);
  return text && f.fix_link ? <Link href={f.fix_link} className="font-medium text-accent-strong underline">{text}</Link> : <span className="text-ink-faint">Nothing to fix</span>;
}

export function DataHealthView({ data }: { data: DataQuality }) {
  const a = answerText(data);
  const findings = problemsFirst(data.problems);
  return (
    <div className="space-y-6">
      <Answer tone={a.tone === "good" ? "good" : a.tone === "bad" ? "bad" : "neutral"}
        source={<>Last {data.hours} h · fixed rules, no estimates · <span data-read-only>Read-only connection</span></>}>
        {a.text}
      </Answer>
      <RawKeptNote lineId={data.line_id} hours={data.hours} />
      {data.truncated && <p className="rounded-lg border border-line bg-accent-soft px-4 py-2 text-sm text-ink">This window holds more values than are checked at once, so the oldest are left out. Pick a shorter period.</p>}

      <section aria-label="Trust per KPI" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {KPI_ORDER.map((k) => {
          const t = data.kpis[k];
          return (
            <div key={k} data-kpi-trust={k} className="rounded-lg border border-line bg-surface px-4 py-3 shadow-card">
              <div className="text-xs font-medium text-ink-muted">{KPI_LABEL[k]}</div>
              <div className="mt-1"><TrustBadge trust={t} kpi={KPI_LABEL[k]} /></div>
              <div className="mt-1 text-xs text-ink-muted">{t.status === "trusted" ? "No data problems." : t.reasons[0] ?? TRUST_LABEL[t.status]}</div>
              {t.status === "check" && <div className="mt-0.5 text-xs text-ink-muted">Affected: {affectedText(t, data.hours)}</div>}
              {t.gaps.map((g) => <div key={g.start} className="mt-0.5 text-xs text-ink-muted">{gapText(g)}</div>)}
            </div>
          );
        })}
      </section>

      {!data.monitored ? (
        <EmptyState title="Nothing to check yet" body="Turn on a live connection for this line and map its signals. The checks start as soon as values arrive."
          action={<Link href={`/lines/${encodeURIComponent(data.line_id)}/data`} className="font-medium text-accent-strong underline">Connect the line&apos;s data</Link>} />
      ) : (
        <>
          <Card>
            <CardHeader title="What needs a look" subtitle="Problems first. A handled item (a counter reset or rollover) is listed so nothing is hidden." />
            {findings.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">Nothing found in the last {data.hours} h.</p> : (
              <>
                <div className="hidden overflow-x-auto md:block">
                  <Table aria-label="Data problems">
                    <thead><tr><Th>Signal</Th><Th>What</Th><Th>Since</Th><Th>Minutes</Th><Th>Fix</Th></tr></thead>
                    <tbody>
                      {findings.map((f) => (
                        <tr key={`${f.code}:${f.address}:${f.since}`} data-finding={f.code} data-severity={f.severity}>
                          <Td><div className="font-medium text-ink">{f.machine_name ?? "Line"} · {f.role_label || "connection"}</div><div className="text-xs text-ink-muted">{f.address}</div></Td>
                          <Td><div className="flex items-center gap-2"><Badge tone={f.severity === "problem" ? "accent" : "neutral"}>{f.title}</Badge>{f.during_production && <Badge tone="danger">During production</Badge>}</div><div className="mt-1 text-xs text-ink-muted">{f.detail}</div></Td>
                          <Td>{sinceText(f)}</Td>
                          <Td className="tabular-nums">{f.severity === "problem" ? minutesText(f.minutes) : "—"}</Td>
                          <Td><FixLink f={f} /></Td>
                        </tr>
                      ))}
                    </tbody>
                  </Table>
                </div>
                <ul className="divide-y divide-line md:hidden" aria-label="Data problems">
                  {findings.map((f) => (
                    <li key={`${f.code}:${f.address}:${f.since}`} data-finding={f.code} data-severity={f.severity} className="space-y-1 px-4 py-3 text-sm">
                      <div className="font-medium text-ink">{f.machine_name ?? "Line"} · {f.role_label || "connection"}</div>
                      <div className="flex flex-wrap items-center gap-2"><Badge tone={f.severity === "problem" ? "accent" : "neutral"}>{f.title}</Badge>{f.during_production && <Badge tone="danger">During production</Badge>}</div>
                      <p className="text-xs text-ink-muted">{f.detail}</p>
                      <p className="text-xs text-ink-muted">{sinceText(f)}{f.severity === "problem" ? ` · ${minutesText(f.minutes)}` : ""}</p>
                      <FixLink f={f} />
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Card>

          <Card>
            <CardHeader title="Every mapped signal" subtitle={`${data.signals.length} signals · last value and when it came`} />
            <div className="overflow-x-auto">
              <Table aria-label="Signals">
                <thead><tr><Th>Machine</Th><Th>Role</Th><Th>Last value</Th><Th>Last seen (UTC)</Th><Th>Values</Th><Th>Status</Th></tr></thead>
                <tbody>
                  {data.signals.map((s) => (
                    <tr key={s.address} data-signal-status={s.status}>
                      <Td>{s.machine_name ?? "—"}</Td><Td>{s.role_label}</Td><Td className="tabular-nums">{s.last_value ?? "—"}</Td>
                      <Td className="tabular-nums">{s.last_seen ? hhmm(s.last_seen) : "never"}</Td><Td className="tabular-nums">{s.samples}</Td>
                      <Td><Badge tone={STATUS_TONE[s.status]}>{STATUS_TEXT[s.status]}</Badge></Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </div>
          </Card>
        </>
      )}
      <p className="text-xs text-ink-faint">Trust labels: {Object.entries(TRUST_LABEL).map(([k, v]) => <span key={k} className="mr-2"><Badge tone={TRUST_TONE[k as keyof typeof TRUST_TONE]}>{v}</Badge></span>)}</p>
    </div>
  );
}
