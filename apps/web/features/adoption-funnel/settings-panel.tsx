"use client";
/** Settings › Product analytics (brief 192): the per-company off switch. Off means nothing is recorded. */
import { useEffect, useState } from "react";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { useTenant } from "@/features/tenants/tenant-provider";
import { FunnelHost } from "./funnel-host";
import { clearRecorded, isRecordingOn, setRecording } from "./store";

export function ProductAnalyticsPanel() {
  const { active } = useTenant();
  const tenant = active?.id ?? "sample";
  const [on, setOn] = useState<boolean | null>(null);
  const [cleared, setCleared] = useState(false);
  // localStorage is only readable on the client.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { setOn(isRecordingOn(tenant)); }, [tenant]);
  if (on == null) return null;
  return (
    <Card aria-label="Product analytics">
      <CardHeader title="Product analytics" subtitle="Helps us see where new people get stuck."
        actions={<Badge tone={on ? "success" : "neutral"}>{on ? "On" : "Off"}</Badge>} />
      <div className="space-y-4 px-4 py-3 text-sm text-ink">
        <p>When on, we record six steps (invited, first login, first upload, first stop viewed, first fix logged, first result viewed) with your company, role, line and the time. No names, no email addresses, no file contents, no screen recording. After your first upload and first fix we ask one optional question, “Was this easy?”.</p>
        <p>When off, nothing is recorded and the question is never shown. Turning it off applies to the whole company.</p>
        <label className="flex items-center gap-2">
          <input type="checkbox" role="switch" aria-label="Record product analytics" checked={on}
            onChange={(e) => { setRecording(tenant, e.target.checked); setOn(e.target.checked); }} />
          <span>Record product analytics for this company</span>
        </label>
        <div>
          <Button onClick={() => { clearRecorded(); setCleared(true); }}>Delete events recorded in this browser</Button>
          <span role="status" className="ml-3 text-xs text-ink-muted">{cleared ? "Deleted." : ""}</span>
        </div>
      </div>
      <FunnelHost />
    </Card>
  );
}
