"use client";
/** The plant PC's line (brief 367), the same on the fleet page and on the plant's own page: what is wrong and three
 *  steps to fix it. A PC that did not report is "not reported", never fine. */
import { Badge, Card, CardHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { useAuth } from "@/lib/auth/auth-provider";
import { useConnectT } from "@/lib/i18n/connect";
import { getPlantPcs } from "./api";
import { message, steps } from "./logic";
import type { PlantPc } from "./types";

export interface PcEntry { key: string; label: string; pc: PlantPc | null | undefined }

export function PlantPcLines({ entries }: { entries: PcEntry[] }) {
  const { t, locale } = useConnectT();
  return (
    <Card>
      <CardHeader title={t("plant_pc.title")} subtitle={t("plant_pc.help")} />
      <ul className="divide-y divide-line" aria-label={t("plant_pc.title")}>
        {entries.map(({ key, label, pc }) => (
          <li key={key} className="space-y-2 px-4 py-3 text-sm">
            <p className="break-words font-medium text-ink">{label}</p>
            {!pc || (!pc.problems.length && pc.state !== "ok") ? <p className="text-ink-muted">{t("plant_pc.not_reported")}</p>
              : !pc.problems.length ? <p className="text-ink-muted">{t("plant_pc.ok")}</p>
              : pc.problems.map((p) => (
                <div key={p.kind} className="space-y-1">
                  <p className="flex flex-wrap items-start gap-2 text-ink">
                    <Badge tone={p.urgent ? "danger" : "info"}>{t(p.urgent ? "plant_pc.urgent" : "plant_pc.warning")}</Badge>
                    <span className="min-w-0 flex-1 break-words">{message(p, t)}</span>
                  </p>
                  <p className="text-xs font-medium text-ink-muted">{t("plant_pc.todo")}</p>
                  <ol className="list-decimal space-y-0.5 break-words pl-5 text-ink-muted">
                    {steps(p.code, t).map((s) => <li key={s}>{s}</li>)}
                  </ol>
                </div>
              ))}
            {pc?.problems.length && pc.reported_at ? (
              <p className="text-xs text-ink-faint">{t("plant_pc.last", { when: new Date(pc.reported_at).toLocaleString(locale === "es" ? "es" : "en-US") })}</p>
            ) : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Mine({ tenantId }: { tenantId: string }) {
  const { t } = useConnectT();
  const { data, error } = useLoad(() => getPlantPcs(tenantId), [tenantId]);
  if (error) return <p className="mt-5 text-sm text-ink-muted">{t("plant_pc.failed")}</p>;
  // another plant's page: nothing of ours belongs on it
  if (!data?.items.length || data.tenant_id !== tenantId) return null;
  return <div className="mt-5"><PlantPcLines entries={data.items.map((pc) => ({ key: pc.site, label: pc.site, pc }))} /></div>;
}

/** On the public status page: only for someone signed in to that plant. Without a sign-in the page says no more than
 *  up, degraded or down. */
export function MyPlantPcs({ tenantId }: { tenantId: string }) {
  const { enabled, user } = useAuth();
  return enabled && !user ? null : <Mine tenantId={tenantId} />;
}
