"use client";
/** What the source says it is (brief 377): its own words as plain text, when it was heard, and the last change. */
import { Badge, Card } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { useIdentityT } from "@/lib/i18n/identity";
import { getIdentity, type ConnectionIdentity, type SourceIdentity as Said } from "./identity-api";

const FIELDS = ["manufacturer", "product", "version", "serial", "broker", "nodes", "certificate", "product_uri", "namespaces"] as const;

/** The name a person would use for it, or "" when the source gave none. */
export function sourceName(said: Said | null | undefined): string {
  if (!said) return "";
  const named = [said.manufacturer, said.product, said.version].filter(Boolean).join(" ");
  return named || said.broker || said.nodes?.join(", ") || "";
}

const shown = (said: Said, f: (typeof FIELDS)[number]) => {
  const v = said[f];
  return Array.isArray(v) ? v.join(", ") : (v ?? "");
};

export function SaidFields({ said }: { said: Said }) {
  const { t } = useIdentityT();
  return (
    <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-2">
      {FIELDS.filter((f) => shown(said, f)).map((f) => (
        <div key={f} className="min-w-0">
          <dt className="text-xs text-ink-muted">{t(`identity.${f}`)}</dt>
          <dd className="break-all text-ink">{shown(said, f)}</dd>
        </div>
      ))}
    </dl>
  );
}

function Change({ change, now }: { change: NonNullable<ConnectionIdentity["change"]>; now: Said }) {
  const { t, locale } = useIdentityT();
  return (
    <div role="status" className="space-y-2 rounded-md border border-line bg-surface-sunken p-3 text-sm">
      <p className="font-semibold text-ink">{t(`identity.change_${change.kind}`)}</p>
      <p className="text-ink-muted">{t("identity.changed_at", { at: new Date(change.at).toLocaleString(locale) })}</p>
      {FIELDS.filter((f) => change.fields.includes(f)).map((f) => (
        <div key={f}>
          <p className="text-xs text-ink-muted">{t(`identity.${f}`)}</p>
          <dl className="grid grid-cols-2 gap-2">
            {([["before", change.before], ["after", now]] as const).map(([k, said]) => (
              <div key={k} className="min-w-0">
                <dt className="text-xs text-ink-faint">{t(`identity.${k}`)}</dt>
                <dd className="break-all text-ink">{shown(said, f)}</dd>
              </div>
            ))}
          </dl>
        </div>
      ))}
    </div>
  );
}

export function SourceIdentityCard({ connectionId }: { connectionId: string }) {
  const { t, locale } = useIdentityT();
  const { data } = useLoad(() => getIdentity(connectionId), [connectionId]);
  if (!data) return null;                        // loading, or this cannot be read: the page works without it
  const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString(locale) : "-");
  const empty = FIELDS.every((f) => !shown(data.identity, f));
  return (
    <Card aria-label={t("identity.title")} className="space-y-3 p-4">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-ink">{t("identity.title")}</h3>
          {data.simulator && <Badge tone="accent">{t("identity.simulator", { name: data.simulator.name })}</Badge>}
          {!API_CONFIGURED && data.reported && <Badge tone="info">{t("identity.sample")}</Badge>}
        </div>
        <p className="text-xs text-ink-muted">{t("identity.claim")}</p>
      </div>
      {data.change && <Change change={data.change} now={data.identity} />}
      {!data.reported ? <p className="text-sm text-ink-muted">{t("identity.not_yet")}</p>
        : empty ? <p className="text-sm text-ink-muted">{t("identity.nothing")}</p> : <SaidFields said={data.identity} />}
      {data.reported && <p className="text-xs text-ink-faint">{t("identity.seen", { first: when(data.first_seen), last: when(data.last_seen) })}</p>}
    </Card>
  );
}
