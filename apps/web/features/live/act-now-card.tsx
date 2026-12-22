"use client";
/** The one "act now" card (brief 284): what is stopped (or how far behind plan), the last fix that worked, who is on
 *  shift, and a button that opens a ticket. It states facts and links the source; it never says a cause or a part is right. */
import Link from "next/link";
import { useT } from "@/lib/i18n/use-locale";
import { Card, ButtonLink } from "@/components/ui/primitives";
import { crewText, lastFixText, ticketHref } from "./kpi-logic";
import type { ActNow } from "./kpi-types";

export function ActNowCard({ card }: { card: ActNow }) {
  const { t } = useT();
  return (
    <Card role="region" aria-label={t("act.title")} data-testid="act-now-card" data-kind={card.kind}
      className="border-l-4 border-l-danger px-4 py-3">
      <p className="text-xs font-semibold text-danger">{t("act.title")}</p>
      <h2 className="mt-1 text-base font-semibold text-ink" data-testid="act-now-title">{card.title}</h2>
      <p className="mt-1 text-sm text-ink-muted">{card.why}</p>
      <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
        {card.kind === "machine_stopped" && (
          <div data-testid="act-now-last-fix">
            <dt className="text-xs text-ink-muted">{t("act.last_fix")}</dt>
            <dd className="text-ink">
              {lastFixText(card.last_fix, t)}
              {card.last_fix && <> · <Link href={card.last_fix.href} className="underline underline-offset-2">{t("act.source")}</Link>
                <span className="block text-xs text-ink-muted">{card.last_fix.why}</span></>}
            </dd>
          </div>
        )}
        <div data-testid="act-now-crew"><dt className="text-xs text-ink-muted">{t("act.on_shift")}</dt><dd className="text-ink">{crewText(card.on_shift, t)}</dd></div>
      </dl>
      <div className="mt-3"><ButtonLink href={ticketHref(card.ticket)} variant="primary">{t("act.ticket")}</ButtonLink></div>
    </Card>
  );
}
