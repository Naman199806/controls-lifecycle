"use client";
/** Plant settings: share field data with OEMs (brief 100). Opt in per OEM, choose what, revoke any time.
 *  Mounted from /settings through integration notes (the settings pages belong to another brief). */
import { useState } from "react";
import { Badge, Button, Card, CardHeader, EmptyState, Skeleton } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { listShares, revokeShare, setShare } from "./api";
import { K_MIN_PLANTS, NEVER_SHARED, SHARE_OPTIONS, shareSummary } from "./logic";
import type { Share, ShareChoice } from "./types";
import { useLoad } from "./use-load";
import { Needs } from "@/features/write-access/needs";

function ShareRow({ share, onSaved }: { share: Share; onSaved: (s: Share) => void }) {
  const [choice, setChoice] = useState<ShareChoice>({ fault_counts: share.fault_counts, part_failures: share.part_failures, mtbf: share.mtbf, fixes: share.fixes });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const dirty = SHARE_OPTIONS.some((o) => choice[o.key] !== share[o.key]);

  async function run(fn: () => Promise<Share>) {
    setBusy(true);
    setError(null);
    try {
      const s = await fn();
      setChoice({ fault_counts: s.fault_counts, part_failures: s.part_failures, mtbf: s.mtbf, fixes: s.fixes });
      onSaved(s);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="font-medium text-ink">{share.oem_name}</p>
          <p className="text-xs text-ink-muted">{shareSummary(share.opted_in ? share : null)}
            {share.opted_in && share.opted_in_at && <> · since {new Date(share.opted_in_at).toLocaleDateString("en-GB")}</>}
            {!share.opted_in && share.revoked_at && <> · stopped {new Date(share.revoked_at).toLocaleDateString("en-GB")}</>}
          </p>
        </div>
        <Badge tone={share.opted_in ? "success" : "neutral"}>{share.opted_in ? "Sharing" : "Not sharing"}</Badge>
      </div>
      <fieldset className="mt-2 grid gap-1 sm:grid-cols-2" disabled={busy}>
        <legend className="sr-only">What to share with {share.oem_name}</legend>
        {SHARE_OPTIONS.map((o) => (
          <label key={o.key} className="flex min-h-10 cursor-pointer items-start gap-2 rounded-md px-2 py-1.5 hover:bg-surface-sunken">
            <input type="checkbox" className="mt-0.5 size-4 accent-[var(--color-accent)]" checked={choice[o.key]}
              onChange={(e) => setChoice({ ...choice, [o.key]: e.target.checked })} />
            <span><span className="text-sm text-ink">{o.label}</span><span className="block text-xs text-ink-muted">{o.hint}</span></span>
          </label>
        ))}
      </fieldset>
      <div className="mt-2 flex flex-wrap gap-2">
        <Needs action="company.settings"><Button size="sm" variant="primary" disabled={busy || !dirty} onClick={() => run(() => setShare(share.oem_org_id, choice))}>
          {share.opted_in ? "Save choices" : "Start sharing"}
        </Button></Needs>
        {share.opted_in && <Needs action="company.settings" hide><Button size="sm" variant="danger" disabled={busy} onClick={() => run(() => revokeShare(share.oem_org_id))}>Stop sharing</Button></Needs>}
      </div>
      {error != null && <ErrorNotice error={error} className="mt-2" />}
    </li>
  );
}

export function PlantSharingPanel() {
  const { data, error, setData } = useLoad(listShares, []);
  return (
    <Card>
      <CardHeader title="Share field data with machine builders"
        subtitle={`Off by default. An OEM sees only totals over at least ${K_MIN_PLANTS} plants running its models, and only what you tick here. Stopping takes effect at the next recompute.`} />
      <div className="border-b border-line bg-surface-sunken px-4 py-2 text-xs text-ink-muted">
        Never shared, whatever you tick: {NEVER_SHARED.join(", ").toLowerCase()}.
      </div>
      {error ? <ErrorNotice error={error} className="m-4" /> : !data ? (
        <div className="space-y-2 p-4">{[0, 1].map((i) => <Skeleton key={i} className="h-24" />)}</div>
      ) : data.length === 0 ? (
        <EmptyState title="No machine builders on Racklore yet" body="When the builder of one of your machines joins, you can choose to share field data with it here." />
      ) : (
        <ul className="divide-y divide-line">
          {data.map((s) => <ShareRow key={s.oem_org_id} share={s} onSaved={(n) => setData(data.map((x) => (x.oem_org_id === n.oem_org_id ? n : x)))} />)}
        </ul>
      )}
    </Card>
  );
}
