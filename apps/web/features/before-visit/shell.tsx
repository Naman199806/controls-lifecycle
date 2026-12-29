"use client";
/** The frame of both public pages: outside the app shell, no sign-in, with its own language choice. */
import type { ReactNode } from "react";
import { BarePage } from "@/components/shell/bare-page";
import { Select } from "@/components/ui/primitives";
import { useBeforeVisitT } from "@/lib/i18n/beforevisit";
import { useLocale } from "@/lib/i18n/current-locale";
import type { Locale } from "@/lib/i18n/locale";

export function VisitShell({ title, children }: { title: string; children: ReactNode }) {
  const { t } = useBeforeVisitT();
  const { chosen, set } = useLocale();
  return (
    <div data-bare-page className="min-h-screen bg-surface-sunken p-4 sm:p-6 print:bg-surface print:p-0"><BarePage />
      <main className="mx-auto max-w-2xl space-y-4 print:space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-lg font-semibold text-ink">{title}</h1>
          <div className="w-32 print:hidden"><Select className="h-11 w-full" aria-label={t("beforevisit.language")} value={chosen} onChange={(e) => set(e.target.value as Locale)}>
            <option value="en">English</option>
            <option value="es">Español</option>
          </Select></div>
        </div>
        {children}
      </main>
    </div>
  );
}
