"use client";
/** Settings > Security: turn every AI feature off, or back on, for the whole company (owners and admins). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton } from "@/features/tenants/settings-ui";
import { getAiSetting, putAiSetting } from "./api";

export function AiSwitchCard() {
  const { data, error, reload } = useLoad(getAiSetting, []);
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);

  async function set(aiOff: boolean) {
    setBusy(true); setSaveError(null);
    try { await putAiSetting(aiOff); reload(); }
    catch (e) { setSaveError(e); }
    finally { setBusy(false); }
  }

  return (
    <Card aria-label="AI features">
      <CardHeader title="AI features"
        subtitle="One switch for the whole company. When off, nothing is sent to an AI provider by any screen or background job."
        actions={data ? <Badge tone={data.ai_off ? "neutral" : "success"}>{data.ai_off ? "AI off" : "AI on"}</Badge> : null} />
      <div className="space-y-3 px-4 py-3 text-sm text-ink">
        {error != null ? <ErrorNotice error={error} /> : !data ? <ListSkeleton rows={2} label="Loading AI setting" /> : (
          <>
            <p>Imports, part matching, risk scores and compatibility verdicts come from fixed rules and keep working. Only owners and admins can change this, and each change is in the audit trail.</p>
            <Button onClick={() => set(!data.ai_off)} disabled={busy}>{data.ai_off ? "Turn AI on" : "Turn AI off"}</Button>
            {saveError != null && <ErrorNotice error={saveError} />}
          </>
        )}
      </div>
    </Card>
  );
}
