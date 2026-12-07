"use client";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, CardHeader, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getPreferences, setDigestOptOut } from "./api";
import { digestSummary } from "./logic";

/** Per-person weekly digest switch. The digest email links back here (#digest) to turn it off. */
export function DigestSettings() {
  const prefs = useLoad(getPreferences, []);
  const [changed, setChanged] = useState<boolean | null>(null);
  const optOut = changed ?? prefs.data?.digest_opt_out ?? null;
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);

  async function toggle(wantEmail: boolean) {
    setSaving(true); setError(null); setSaved(false);
    try {
      const p = await setDigestOptOut(!wantEmail);
      setChanged(p.digest_opt_out);
      setSaved(true);
    } catch (e) {
      setError(e);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card id="digest" aria-labelledby="digest-title" className="self-start">
      <CardHeader title={<span id="digest-title">Weekly digest email</span>} subtitle="Your setting only. Other people keep theirs." />
      <div className="space-y-3 px-4 py-3">
        {prefs.error != null ? (
          <ErrorNotice error={prefs.error} />
        ) : optOut === null ? (
          <Skeleton className="h-16" />
        ) : (
          <>
            <label className="flex min-h-10 cursor-pointer items-center justify-between gap-3">
              <span className="text-sm font-medium text-ink">Email me a weekly digest</span>
              <input
                type="checkbox" role="switch" checked={!optOut} disabled={saving}
                onChange={(e) => toggle(e.target.checked)}
                className="size-5 accent-accent focus-visible:outline-2 focus-visible:outline-accent"
              />
            </label>
            <p className="text-sm text-ink-muted">{digestSummary(optOut)}</p>
            {saved && <p role="status" className="text-xs text-success">{optOut ? "Digest turned off." : "Digest turned on."}</p>}
            {error != null && <ErrorNotice error={error} />}
          </>
        )}
        <p className="border-t border-line pt-3 text-xs text-ink-faint">
          The digest lists each alert with its source. Risk scores are planning signals: they do not say whether a part is
          compatible or safe to install.
        </p>
      </div>
    </Card>
  );
}
