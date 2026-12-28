"use client";
/** Weekly review (brief 359): temporary repairs older than a week and items carried more than five shifts. About
 *  machines: no person, shift or team is counted or ranked. */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, CardHeader } from "@/components/ui/primitives";
import { useT } from "@/lib/i18n/use-locale";
import { useLoad } from "../plants/use-load";
import { getCarriedOver } from "./api";
import { carriedText, named } from "./logic";

export function CarriedReview({ lineId }: { lineId: string }) {
  const { t, locale } = useT();
  const got = useLoad(() => getCarriedOver(lineId), [lineId]);
  if (got.error != null) return <ErrorNotice error={got.error} />;
  if (!got.data) return null;
  const rows = [
    { title: t("carry.review_temporary"), items: got.data.temporary.map((r) => ({ key: r.id, href: r.href, text: named({ machine_name: r.machine_name, text: r.what }), carried: r.carried })) },
    { title: t(got.data.calendar ? "carry.review_shifts" : "carry.review_days"), items: got.data.open.map((i) => ({ key: i.ref, href: i.href, text: named(i), carried: i.carried })) },
  ];
  return (
    <Card aria-label={t("carry.review_title")} data-testid="carried-review" className="mb-4 break-inside-avoid">
      <CardHeader title={t("carry.review_title")} subtitle={t("carry.review_sub")} />
      {rows.map((g) => (
        <section key={g.title} aria-label={g.title} className="border-t border-line px-4 py-3 text-sm">
          <h3 className="font-semibold text-ink">{g.title}</h3>
          {g.items.length === 0 ? <p className="text-ink-muted">{t("carry.none")}</p> : (
            <ul className="mt-1 space-y-1">
              {g.items.map((i) => (
                <li key={i.key}>
                  <Link className="underline" href={i.href}>{i.text}</Link>
                  {i.carried && <span className="text-ink-muted"> · {carriedText(i.carried, t, locale)}</span>}
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </Card>
  );
}
