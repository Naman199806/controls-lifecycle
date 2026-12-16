"use client";
/** /people/{id}: the record. The person, their chain above and admins all see this same page. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { CONTRIBUTION_USES_API, getAccess, getRecord, getSettings, saveNote } from "./api";
import { Footer, onePagerHref, PeriodSelect, TurnedOff } from "./bits";
import { ACCESS_LABEL, contextShort, grouped } from "./logic";
import type { Contribution } from "./types";

export function NoteCard({ record, side, title }: { record: Contribution; side: "person" | "manager"; title: string }) {
  const note = record.notes[side];
  const editable = side === "person" ? record.may.write_person_note : record.may.write_manager_note;
  const [text, setText] = useState(note?.text ?? "");
  const [saved, setSaved] = useState(false);
  const [failed, setFailed] = useState<unknown>(null);
  async function save() {
    setFailed(null);
    try { await saveNote(record.person.id, record.period.key, text); setSaved(true); } catch (e) { setFailed(e); }
  }
  return (
    <Card data-testid={`note-${side}`}>
      <CardHeader title={title} subtitle={note ? `By ${note.author}` : undefined} />
      <div className="space-y-2 px-4 py-3 text-sm">
        {editable ? (
          <>
            <textarea aria-label={title} value={text} maxLength={2000} rows={3} onChange={(e) => { setText(e.target.value); setSaved(false); }}
              className="w-full rounded-md border border-line bg-surface p-2 text-sm text-ink" />
            <Button onClick={save}>Save note</Button> {saved && <span role="status" className="text-ink-muted">Saved</span>}
            {failed != null && <ErrorNotice error={failed} />}
          </>
        ) : <p className={note ? "text-ink" : "text-ink-muted"}>{note?.text ?? "No note."}</p>}
      </div>
    </Card>
  );
}

function AccessCard({ personId, period }: { personId: string; period: string }) {
  const { data, error } = useLoad(() => getAccess(personId), [personId, period]);
  return (
    <Card data-testid="access-log" className="print:hidden">
      <CardHeader title="Who has viewed or exported this" />
      {error != null ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={2} label="Loading who has viewed this" /> : data.length === 0
        ? <p className="px-4 py-3 text-sm text-ink-muted">Nobody yet.</p>
        : <ul className="divide-y divide-line">{data.map((a, i) => (
            <li key={i} className="px-4 py-2 text-sm">{a.who}: {ACCESS_LABEL[a.action] ?? a.action}{a.period ? ` (${a.period})` : ""} <span className="text-ink-muted">{new Date(a.at).toLocaleString()}</span></li>
          ))}</ul>}
    </Card>
  );
}

export function RecordView({ personId, period, onPeriod }: { personId: string; period: string; onPeriod: (p: string) => void }) {
  const settings = useLoad(getSettings, []);
  const off = settings.data?.mode === "off";
  const { data, error } = useLoad(() => (settings.data && !off ? getRecord(personId, period, "record") : Promise.resolve(null)), [personId, period, settings.data?.mode]);
  if (settings.error != null) return <ErrorNotice error={settings.error} />;
  if (off) return <div className="mx-auto max-w-[900px] space-y-4"><PageHeader title="Contribution record" /><TurnedOff /><Footer /></div>;
  if (error != null) return <ErrorNotice error={error} />;
  if (!data || data.period.key !== period) return <SkeletonRows rows={8} label="Loading the record" />;
  const short = contextShort(data.context);
  return (
    <div className="mx-auto max-w-[1100px] space-y-4">
      <PageHeader eyebrow={[data.person.title, data.person.department, data.person.manager && `Manager: ${data.person.manager}`].filter(Boolean).join(" · ")}
        title={data.person.name} description={`Contribution record, ${data.period.label}. Each number links to its source.`}
        actions={<>{!CONTRIBUTION_USES_API && <Badge tone="info">Sample data</Badge>}<PeriodSelect value={period} onChange={onPeriod} />
          <ButtonLink href={onePagerHref(personId, period)}>One-pager</ButtonLink></>} />
      <Card data-testid="context">
        <CardHeader title="Context for these numbers" subtitle="A low number on a hard line is context, not blame." />
        <ul className="space-y-1 px-4 py-3 text-sm">
          <li>{data.context.workload.sentence}</li>
          {data.context.lines.map((l) => <li key={l.id}><Link href={l.href} className="underline">{l.sentence}</Link></li>)}
        </ul>
      </Card>
      {grouped(data.metrics).map((g) => (
        <section key={g.key} aria-label={g.title} data-testid={`group-${g.key}`} className="space-y-2">
          <h2 className="text-sm font-semibold text-ink">{g.title}</h2>
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {g.metrics.map((m) => (
              <li key={m.key} data-testid="metric" className="rounded-lg border border-line bg-surface p-3 text-sm shadow-card">
                <p className="text-ink-muted">{m.label}</p>
                <p className="text-2xl font-semibold text-ink tabular-nums">{m.display}</p>
                <p className="text-xs text-ink-muted">{m.sentence}</p>
                <p data-testid="metric-context" className="mt-1 text-xs text-ink-faint" title={m.context || undefined}>{short}</p>
                {m.sources.length > 0 && (
                  <details className="mt-1">
                    <summary className="cursor-pointer py-1 text-xs underline">Sources ({m.sources.length})</summary>
                    <ul className="mt-1 space-y-1 text-xs">
                      {m.sources.map((s, i) => <li key={i}><Link href={s.href} className="underline">{s.label}</Link>
                        <span className="text-ink-muted">{[s.detail, s.on].filter(Boolean).map((x) => ` · ${x}`).join("")}</span></li>)}
                    </ul>
                  </details>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
      <NoteCard key={`p${period}`} record={data} side="person" title={`Note from ${data.person.name}`} />
      <NoteCard key={`m${period}`} record={data} side="manager" title="Manager's note" />
      <AccessCard personId={personId} period={period} />
      <Footer text={data.footer} />
    </div>
  );
}
