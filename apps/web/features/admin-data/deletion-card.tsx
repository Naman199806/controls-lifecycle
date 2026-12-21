"use client";
/** Delete for real: one admin asks, a second approves, 7-day hold (brief 303). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { fmtTime } from "@/features/compliance/logic";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { approveDeletion, cancelDeletion, listDeletions, requestDeletion } from "./api";
import { deletionStage, holdLeft, pendingDeletion } from "./logic";

export function DeletionCard() {
  const { data, error, reload } = useLoad(listDeletions, []);
  const [reason, setReason] = useState("");
  const [name, setName] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [second, setSecond] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const pending = data ? pendingDeletion(data.items) : null;

  async function submit() {
    setBusy(true); setErr(null);
    try { await requestDeletion({ reason: reason.trim(), confirm_name: name.trim() }); setReason(""); setName(""); reload(); }
    catch (e) { setErr(e); } finally { setBusy(false); setConfirm(false); }
  }

  async function cancel(id: string) {
    setBusy(true); setErr(null);
    try { await cancelDeletion(id); reload(); } catch (e) { setErr(e); } finally { setBusy(false); }
  }

  async function approve(id: string) {
    setBusy(true); setErr(null);
    try { await approveDeletion(id); reload(); } catch (e) { setErr(e); } finally { setBusy(false); setSecond(false); }
  }
  return (
    <Card className="border-danger/40">
      <CardHeader title="Delete this company"
        subtitle="Removes every record and file after two admins agree and a 7-day hold. You get a signed certificate by email. Export your data first." />
      <div className="space-y-3 px-4 py-3">
        {error != null ? <ErrorNotice error={error} /> : !data ? <ListSkeleton rows={2} label="Loading deletion requests" /> : pending ? (
          <div className="space-y-3">
            <Notice tone="danger">
              {deletionStage(pending) === "approved"
                ? <>Approved by a second admin. It runs {fmtTime(pending.hold_until)} ({holdLeft(pending.hold_until)} left) unless an owner or admin cancels it.</>
                : <>Requested {fmtTime(pending.requested_at)}. Nothing is deleted until a second owner or admin approves; the 7-day hold starts then.</>}
              {" "}Reason: {pending.reason}
            </Notice>
            <div className="flex flex-wrap gap-2">
              {deletionStage(pending) === "you-approve" && <Button variant="danger" onClick={() => setSecond(true)} disabled={busy}>Approve deletion</Button>}
              <Button onClick={() => cancel(pending.id)} disabled={busy}>{busy ? "Working…" : "Cancel deletion"}</Button>
            </div>
            {deletionStage(pending) === "you-wait" && <p className="text-xs text-ink-muted">You asked for this, so someone else has to approve it.</p>}
          </div>
        ) : (
          <>
            <Field label="Reason" hint="Kept with the request in the audit trail.">
              <Input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="Pilot finished" />
            </Field>
            <Field label="Type the company name to confirm">
              <Input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} autoComplete="off" />
            </Field>
            <Button variant="danger" onClick={() => setConfirm(true)} disabled={busy || !reason.trim() || !name.trim()}>Request deletion</Button>
            {data.items.length > 0 && (
              <p className="text-xs text-ink-muted">
                Earlier requests: {data.items.map((x) => `${x.status} ${fmtTime(x.requested_at)}`).join("; ")}.
              </p>
            )}
          </>
        )}
        {err != null && <ErrorNotice error={err} />}
      </div>
      <ConfirmDialog open={confirm} title="Request deletion of this company?" confirmLabel="Request deletion" busy={busy}
        body="Nothing is deleted until a second owner or admin approves, and then not for 7 days. Any owner or admin can cancel until then. After that, every record and file of this company is removed and cannot be restored; we keep only the deletion certificate (company name, dates, row counts). Data still on a collector PC is not reached: uninstall the collector there."
        onConfirm={submit} onClose={() => setConfirm(false)} />
      <ConfirmDialog open={second} title="Approve deleting this company?" confirmLabel="Approve deletion" busy={busy}
        body="You are the second person. After a 7-day hold every record and file of this company is removed and cannot be restored."
        onConfirm={() => pending && approve(pending.id)} onClose={() => setSecond(false)} />
    </Card>
  );
}
