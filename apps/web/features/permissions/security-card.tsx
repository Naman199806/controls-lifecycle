"use client";
/** Session timeout per plant, and how roles map from an identity-provider group (documented; no SSO build yet). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, Field, Select } from "@/components/ui/primitives";
import { listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { getSecurity, saveSecurity } from "./api";
import { TIMEOUT_CHOICES, timeoutLabel } from "./logic";

export function SecurityCard({ admin }: { admin: boolean }) {
  const { data, error, reload } = useLoad(async () => {
    const plants = await listPlants();
    return Promise.all(plants.map(async (p) => ({ plant: p, sec: await getSecurity(p.id) })));
  }, []);
  const [busy, setBusy] = useState<string | null>(null);
  const [fail, setFail] = useState<unknown>(null);
  const [note, setNote] = useState<string | null>(null);

  async function change(plantId: string, name: string, minutes: number) {
    setBusy(plantId); setFail(null); setNote(null);
    try { await saveSecurity(plantId, minutes); setNote(`${name}: people are signed out after ${timeoutLabel(minutes)} without activity.`); reload(); }
    catch (e) { setFail(e); } finally { setBusy(null); }
  }

  return (
    <Card>
      <div className="border-b border-line px-4 py-3">
        <h2 className="text-sm font-semibold text-ink">Session timeout</h2>
        <p className="mt-0.5 text-xs text-ink-muted">How long someone can sit idle before they must sign in again. Shorter is safer on shared screens.</p>
      </div>
      <div className="space-y-3 px-4 py-3">
        {note && <Notice tone="success" role="status">{note}</Notice>}
        {(error ?? fail) != null && <ErrorNotice error={error ?? fail} />}
        {!data && !error ? <ListSkeleton rows={1} label="Loading session settings" /> : data?.map(({ plant, sec }) => (
          <Field key={plant.id} label={`${plant.name}: sign out after`}>
            <Select value={sec.session_timeout_minutes} disabled={!admin || busy === plant.id}
              onChange={(e) => change(plant.id, plant.name, Number(e.target.value))}>
              {[...new Set([...TIMEOUT_CHOICES, sec.session_timeout_minutes])].sort((a, b) => a - b)
                .map((m) => <option key={m} value={m}>{timeoutLabel(m)}</option>)}
            </Select>
          </Field>
        ))}
        {!admin && <p className="text-xs text-ink-faint">Only a plant admin can change this.</p>}
        <div className="border-t border-line pt-3">
          <h3 className="text-xs font-semibold text-ink">Single sign-on and roles</h3>
          <p className="mt-1 text-xs text-ink-muted">
            When your identity provider is connected, a person&apos;s role comes from their group there (for example a group named
            Plant-Quality gives the Quality role; a group for plant admins gives admin). Not built yet: <code>docs/sso-role-mapping.md</code>
            explains the mapping and what to ask your IT team for.
          </p>
        </div>
      </div>
    </Card>
  );
}
