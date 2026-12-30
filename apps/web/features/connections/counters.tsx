"use client";
/** Where each counter of a connection starts again (brief 382): the limit found in the readings and how often, or what
 *  a person who may change signals set instead. Setting it works the numbers out again; nothing is sent to the plant. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton } from "@/features/tenants/settings-ui";
import { Needs } from "@/features/write-access/needs";
import { useCounterT } from "@/lib/i18n/counter";
import type { Translate } from "@/lib/i18n/locale";
import { getCounters, setCounter } from "./api";
import type { Counter } from "./types";

export function counterText(t: Translate, c: Counter, number: (n: number) => string): string {
  if (c.reset_by_hand) return t("counter.by_hand");
  if (c.set_limit != null) return t("counter.set_limit", { limit: number(c.set_limit), seen: c.seen });
  if (c.found_limit == null) return t("counter.none");
  return t(c.seen === 1 ? "counter.found_once" : "counter.found", { limit: number(c.found_limit), seen: c.seen });
}

type How = "rule" | "limit" | "hand";

function Change({ connectionId, c, onDone, onCancel }: { connectionId: string; c: Counter; onDone: () => void; onCancel: () => void }) {
  const { t } = useCounterT();
  const [how, setHow] = useState<How>(c.reset_by_hand ? "hand" : c.set_limit != null ? "limit" : "rule");
  const [limit, setLimit] = useState(String(c.set_limit ?? c.found_limit ?? ""));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return (
    <form className="mt-2 grid items-end gap-3 sm:grid-cols-[1fr_1fr_auto]" onSubmit={async (e) => {
      e.preventDefault();
      const n = Number(limit);
      if (how === "limit" && !(Number.isInteger(n) && n >= 1 && n <= 4_294_967_295)) { setError(new Error(t("counter.need"))); return; }
      setBusy(true); setError(null);
      try {
        await setCounter(connectionId, { address: c.address, limit: how === "limit" ? n : null, reset_by_hand: how === "hand" });
        onDone();
      } catch (err) { setError(err); setBusy(false); }
    }}>
      <Field label={t("counter.how")}>
        <Select value={how} onChange={(e) => setHow(e.target.value as How)}>
          <option value="rule">{t("counter.how_rule")}</option>
          <option value="limit">{t("counter.how_limit")}</option>
          <option value="hand">{t("counter.how_hand")}</option>
        </Select>
      </Field>
      {how === "limit" ? (
        <Field label={t("counter.limit")}>
          <Input type="number" min={1} max={4294967295} inputMode="numeric" value={limit} onChange={(e) => setLimit(e.target.value)} />
        </Field>
      ) : <span className="hidden sm:block" />}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy}>{t("counter.save")}</Button>
        <Button type="button" variant="ghost" onClick={onCancel}>{t("counter.cancel")}</Button>
      </div>
      {error != null && <div className="sm:col-span-3"><ErrorNotice error={error} /></div>}
    </form>
  );
}

export function CountersPanel({ connectionId }: { connectionId: string }) {
  const { t, locale } = useCounterT();
  const got = useLoad(() => getCounters(connectionId), [connectionId]);
  const [open, setOpen] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  if (got.error != null) return <ErrorNotice error={got.error} />;
  if (!got.data) return <ListSkeleton rows={2} label={t("counter.loading")} />;
  if (!got.data.length) return null;
  const number = (n: number) => n.toLocaleString(locale);
  return (
    <Card role="region" aria-label={t("counter.title")}>
      <CardHeader title={t("counter.title")} subtitle={t("counter.sub")} />
      {saved && <p role="status" className="px-4 pt-3 text-sm text-ink">{t("counter.saved")}</p>}
      <ul className="divide-y divide-line">
        {got.data.map((c) => (
          <li key={c.address} className="px-4 py-3 text-sm text-ink">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <p className="font-medium">{c.machine_name} · {t(`counter.role_${c.role}`)}</p>
                <p className="break-all font-mono text-xs text-ink-muted">{c.address}</p>
                <p className="mt-1">{counterText(t, c, number)}</p>
                {c.data_type && <p className="text-xs text-ink-muted">{t("counter.type", { type: c.data_type })}</p>}
              </div>
              <Needs action="connections.edit" hide>
                {open !== c.address && <Button variant="secondary" onClick={() => { setOpen(c.address); setSaved(false); }}>{t("counter.change")}</Button>}
              </Needs>
            </div>
            {open === c.address && (
              <Change connectionId={connectionId} c={c} onCancel={() => setOpen(null)}
                onDone={() => { setOpen(null); setSaved(true); got.reload(); }} />
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
