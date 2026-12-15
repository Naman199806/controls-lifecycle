"use client";
/** The plant's named approver reads the exact study and approves it (no login). The approval is bound to the exact text
 *  and numbers; the plant name and the logo each need their own tick. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, EmptyState, Field, Input } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { approveEvidenceStudy, getEvidenceStudy } from "./api";
import { StudyView } from "./study-view";
import type { EvidenceStudy } from "./types";

function Answer({ study, onDone }: { study: EvidenceStudy; onDone: () => void }) {
  const [f, setF] = useState({ name: "", role: "", plantName: false, logo: false });
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    try { await approveEvidenceStudy(study.id, f); onDone(); } catch (err) { setError(err); } finally { setBusy(false); }
  }
  return (
    <Card>
      <CardHeader title="Your approval" subtitle={`Only ${study.approver_name} can approve this. You approve exactly the words and numbers above.`} />
      <form className="space-y-3 px-4 py-3" onSubmit={submit} aria-label="Approve this case study">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Your name"><Input required maxLength={120} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Your role"><Input required maxLength={120} placeholder="Plant manager" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })} /></Field>
        </div>
        {!study.anonymised && (
          <label className="flex items-start gap-2 text-sm text-ink"><input type="checkbox" className="mt-1" checked={f.plantName} onChange={(e) => setF({ ...f, plantName: e.target.checked })} />
            I approve showing our plant&apos;s name as &ldquo;{study.plant_name}&rdquo;.</label>)}
        {study.logo && (
          <label className="flex items-start gap-2 text-sm text-ink"><input type="checkbox" className="mt-1" checked={f.logo} onChange={(e) => setF({ ...f, logo: e.target.checked })} />
            I approve showing our logo ({study.logo.name}).</label>)}
        <Button type="submit" variant="primary" disabled={busy || !f.name.trim() || !f.role.trim()}>Approve this case study</Button>
        {error != null && <ErrorNotice error={error} />}
      </form>
    </Card>
  );
}

export function EvidenceApprovalView({ id }: { id: string }) {
  const view = useLoad(() => (id ? getEvidenceStudy(id) : Promise.reject(new Error("This link has no case study."))), [id]);
  const [done, setDone] = useState(false);
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-ink">Approve a case study</h2>
        <p className="mt-0.5 text-sm text-ink-muted">Racklore would like to publish this one-page study. It is shown exactly as below, and nothing is published without your approval.</p>
      </div>
      {view.error != null ? <EmptyState title="This link cannot be used" body="The study was not found. Ask your Racklore contact for a new link." />
        : !view.data ? <ListSkeleton rows={3} label="Loading the case study" />
        : view.data.status !== "awaiting_approval" && !done ? <EmptyState title={view.data.status === "approved" ? "Already approved" : "Not ready for approval"} body={view.data.status === "approved" ? "This study has been approved." : "The study is being edited. You will get a new link when it is ready."} />
        : (
          <>
            <Card><div className="px-4 py-3"><StudyView study={view.data} /></div></Card>
            {done ? <Notice tone="info" role="status">Thank you. You approved this case study. It can now be exported with the line &ldquo;Approved by your role on today&apos;s date&rdquo;.</Notice>
              : <Answer study={view.data} onDone={() => setDone(true)} />}
          </>
        )}
    </div>
  );
}
