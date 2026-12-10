"use client";
/** The plant contact's signed approval link (brief 136): they see exactly what would be published, then approve (with an
 *  optional quote in their own words, and explicit approval of the plant's name when it is shown) or ask for changes.
 *  The link works once. No login. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, EmptyState, Field, Input } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { approveCaseStudy, getApproval, requestCaseStudyChanges } from "./api";
import { MetricList } from "./case-studies-view";
import { dateLabel, validateApproval } from "./logic";
import type { CaseStudyApprovalView, CaseStudyApprove } from "./types";

const area = "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent-strong focus:outline-none focus:ring-2 focus:ring-accent/30";

function Answer({ view, token }: { view: CaseStudyApprovalView; token: string }) {
  const [f, setF] = useState<CaseStudyApprove>({ approver_name: "", approver_role: "", quote_text: "", plant_name_approved: false });
  const [mode, setMode] = useState<"approve" | "changes">("approve");
  const [note, setNote] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const invalid = mode === "approve" ? validateApproval(f, view.anonymized)
    : !f.approver_name.trim() ? "Enter your name." : !note.trim() ? "Say what should change." : null;
  const set = (k: keyof CaseStudyApprove, v: unknown) => setF((x) => ({ ...x, [k]: v }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (invalid) return;
    setBusy(true); setError(null);
    try {
      const r = mode === "approve"
        ? await approveCaseStudy(token, { ...f, quote_text: f.quote_text?.trim() || null })
        : await requestCaseStudyChanges(token, f.approver_name, note);
      setDone(r.message);
    } catch (err) { setError(err); } finally { setBusy(false); }
  }

  if (done) return <Notice tone="info" role="status">{done}</Notice>;
  return (
    <Card>
      <CardHeader title="Your answer" subtitle="Approve the study as shown, or ask for changes. Nothing is published without your approval." />
      <form className="space-y-3 px-4 py-3" onSubmit={submit}>
        <div className="flex gap-2" role="radiogroup" aria-label="Answer">
          <Button variant={mode === "approve" ? "primary" : "secondary"} aria-pressed={mode === "approve"} onClick={() => setMode("approve")}>Approve</Button>
          <Button variant={mode === "changes" ? "primary" : "secondary"} aria-pressed={mode === "changes"} onClick={() => setMode("changes")}>Ask for changes</Button>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Your name"><Input required maxLength={120} value={f.approver_name} onChange={(e) => set("approver_name", e.target.value)} /></Field>
          {mode === "approve" && <Field label="Your role"><Input required maxLength={120} placeholder="Maintenance manager" value={f.approver_role} onChange={(e) => set("approver_role", e.target.value)} /></Field>}
        </div>
        {mode === "approve" ? (
          <>
            <Field label="A quote (optional)" hint={view.anonymized ? "In your own words. Shown with your role only, not your name." : "In your own words. Shown with your name and role."}>
              <textarea className={area} rows={3} maxLength={600} value={f.quote_text ?? ""} onChange={(e) => set("quote_text", e.target.value)} />
            </Field>
            {!view.anonymized && (
              <label className="flex items-start gap-2 text-sm text-ink">
                <input type="checkbox" className="mt-1" checked={f.plant_name_approved} onChange={(e) => set("plant_name_approved", e.target.checked)} />
                I approve showing our plant&apos;s name as &ldquo;{view.plant_display_name}&rdquo;.
              </label>
            )}
          </>
        ) : (
          <Field label="What should change"><textarea className={area} rows={3} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        )}
        {invalid && (f.approver_name || note) ? <p className="text-sm text-ink-muted">{invalid}</p> : null}
        <Button type="submit" variant="primary" disabled={busy || !!invalid}>{mode === "approve" ? "Approve this case study" : "Send my changes"}</Button>
        {error != null && <ErrorNotice error={error} />}
      </form>
    </Card>
  );
}

export function ApprovalView({ token }: { token: string }) {
  const view = useLoad(() => (token ? getApproval(token) : Promise.reject(new Error("This approval link has no token."))), [token]);
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-ink">Approve a case study</h2>
        <p className="mt-0.5 text-sm text-ink-muted">Racklore would like to publish this one-page study of your pilot. It is shown exactly as below.</p>
      </div>
      {view.error != null ? <EmptyState title="This link cannot be used" body="It was already used, it expired, or the study was withdrawn. Ask your Racklore contact for a new link." />
        : !view.data ? <ListSkeleton rows={3} label="Loading the case study" />
        : (
          <>
            <Card>
              <CardHeader title={view.data.title} subtitle={<>Shown as <span className="font-medium text-ink">{view.data.who}</span>{view.data.link_expires_at ? ` · link valid until ${dateLabel(view.data.link_expires_at)}` : ""}</>} />
              <div className="space-y-3 px-4 py-3">
                {view.data.summary && <p className="text-sm text-ink">{view.data.summary}</p>}
                <MetricList metrics={view.data.metrics} />
                <p className="text-xs text-ink-muted">{view.data.notice}</p>
              </div>
            </Card>
            <Answer view={view.data} token={token} />
          </>
        )}
    </div>
  );
}
