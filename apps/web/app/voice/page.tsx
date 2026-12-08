"use client";
/** Voice mode, step one: pick the line (brief 96, line-first). Phone-first: one big row per line. */
import Link from "next/link";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, EmptyState } from "@/components/ui/primitives";
import { listLines, listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { t } from "@/features/voice/i18n";
import { useVoiceLang } from "@/features/voice/use-voice-lang";
import { API_CONFIGURED } from "@/lib/api";

function VoiceLinesInner() {
  const [lang] = useVoiceLang();
  const data = useLoad(async () => {
    const plants = await listPlants();
    const lines = await Promise.all(plants.map(async (p) => ({ plant: p, lines: await listLines(p.id) })));
    return lines.filter((x) => x.lines.length > 0);
  }, []);

  return (
    <div className="mx-auto max-w-xl">
      <header className="mb-4">
        <p className="text-xs font-medium uppercase tracking-wide text-ink-muted">{t("title", lang)}</p>
        <h1 className="text-xl font-semibold text-ink">{t("pickLine", lang)}</h1>
        <p className="mt-1 text-sm text-ink-muted">{t("pickLineBody", lang)}</p>
        {!API_CONFIGURED && <div className="mt-2"><Badge tone="info">Sample data</Badge></div>}
      </header>
      {data.error != null ? <ErrorNotice error={data.error} /> : !data.data ? <SkeletonRows rows={4} label="Loading lines" /> :
        data.data.length === 0 ? (
          <EmptyState title={t("noLines", lang)} body={t("noLinesBody", lang)} />
        ) : (
          <div className="space-y-5">
            {data.data.map(({ plant, lines }) => (
              <section key={plant.id}>
                <h2 className="mb-2 text-sm font-semibold text-ink">{plant.name}</h2>
                <ul className="space-y-2">
                  {lines.map((l) => (
                    <li key={l.id}>
                      <Link href={`/voice/${encodeURIComponent(l.id)}`}
                        className="flex min-h-14 items-center justify-between rounded-lg border border-line bg-surface px-4 py-3 text-base font-medium text-ink shadow-card hover:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                        <span>{l.name}</span>
                        <span className="text-sm text-accent-strong">{t("openLine", lang)} →</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        )}
    </div>
  );
}

export default function VoiceLinesPage() {
  return <Suspense fallback={<SkeletonRows rows={4} />}><VoiceLinesInner /></Suspense>;
}
