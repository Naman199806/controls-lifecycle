"use client";
/** "What's wrong?" on a phone: the likely causes for a fault code, ranked by past fixes on this machine, each with
 *  its cited source, its steps and the spare's bin and quantity. Cited facts only: nothing here says a part is
 *  compatible or safe to install. Works from the saved copy offline. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { useT } from "@/lib/i18n/use-locale";
import { formatDate, type Locale, type Translate } from "@/lib/i18n";
import { loadCard } from "./api";
import { normCode, rankCauses, spareWhere } from "./fault-logic";
import { BigButton, Section } from "./ui";

const dayIn = (locale: Locale, t: Translate) => (iso: string | null) => (iso ? formatDate(locale, iso, { day: "numeric", month: "short", year: "numeric" }) : t("fault.undated"));

export function FaultView({ machineId, code, onLog, onBack }: { machineId: string; code: string; onLog: (cause: number) => void; onBack: () => void }) {
  const { t, locale } = useT();
  const day = dayIn(locale, t);
  const load = useLoad(() => loadCard(machineId), [machineId]);
  if (load.error) return <div className="space-y-3"><ErrorNotice error={load.error} /><BigButton onClick={onBack}>{t("fault.back")}</BigButton></div>;
  if (!load.data) return <div aria-label={t("fault.loading")} className="space-y-3"><Skeleton className="h-8 w-56" /><Skeleton className="h-28 w-full" /></div>;
  const { card } = load.data;
  const c = normCode(code);
  const fault = card.open_faults.find((f) => normCode(f.fault_code) === c);
  const causes = rankCauses(card, c);
  return (
    <div className="space-y-4" data-testid="fault-view">
      <header className="min-w-0">
        <p className="text-sm font-medium text-ink-muted">{card.machine.name}</p>
        <h1 className="text-2xl font-bold text-ink">{c ? <span className="font-mono">{c}</span> : t("fault.fault")}{fault ? ` · ${fault.title}` : ""}</h1>
      </header>
      {causes.length === 0 ? (
        <Section title={t("fault.causes")} count={0}>
          <p className="text-base text-ink-muted">{t("fault.none")}</p>
          <BigButton tone="primary" onClick={() => onLog(-1)} className="mt-3 w-full">{t("fault.log_fix")}</BigButton>
        </Section>
      ) : causes.map((x, i) => (
        <section key={x.fix} aria-label={t("fault.cause_aria", { n: i + 1 })} className="rounded-lg border-2 border-ink/50 bg-surface">
          <h2 className="border-b-2 border-ink/50 px-4 py-2.5 text-base font-semibold text-ink">
            {i + 1}. {x.fix}
          </h2>
          <div className="space-y-3 px-4 py-3">
            <p className="text-sm text-ink-muted">
              {t(x.matchesCode ? "fault.fixed_code" : "fault.fixed_times", { n: x.times, code: c, date: day(x.lastDone) })}
            </p>
            <div>
              <p className="text-sm font-semibold text-ink">{t(x.stepsSource ? "fault.steps" : "fault.steps_past")}</p>
              <ol className="list-decimal space-y-1 pl-5 text-base text-ink">{x.steps.map((s) => <li key={s}>{s}</li>)}</ol>
            </div>
            {x.spares.length > 0 && (
              <div>
                <p className="text-sm font-semibold text-ink">{t("fault.spare")}</p>
                <ul className="text-base text-ink">
                  {x.spares.map((p) => (
                    <li key={p.catalog_number}><span className="font-mono">{p.raw_catalog_number}</span>{": "}{t("fault.on_shelf", { n: p.on_shelf })}{spareWhere(p) ? `, ${spareWhere(p)}` : ""}</li>
                  ))}
                </ul>
              </div>
            )}
            <div>
              <p className="text-sm font-semibold text-ink">{t("fault.source")}</p>
              <ul className="text-sm text-ink-muted">
                {x.stepsSource && <li>{x.stepsSource}</li>}
                {x.cites.map((s, j) => <li key={j}>{s.label} · {day(s.when)}</li>)}
              </ul>
            </div>
            <BigButton tone={i === 0 ? "primary" : "secondary"} onClick={() => onLog(i)} className="w-full">{t("fault.log_this")}</BigButton>
          </div>
        </section>
      ))}
      <p className="text-sm text-ink-muted">{t("fault.facts")}</p>
    </div>
  );
}
