"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cx } from "@/components/ui/primitives";
import { linkOpens } from "@/features/access/logic";
import { useAccessView } from "@/features/access/store";
import { useSettingsNavT } from "@/lib/i18n/settingsnav";
import { SETTINGS_GROUPS } from "./settings-groups";

/** Settings sub-nav (brief 375): grouped, a vertical list on desktop, a scrollable tab row on phones. */
export function SettingsNav() {
  const pathname = usePathname();
  const { t } = useSettingsNavT();
  const view = useAccessView();
  // Brief 392: a tab the server would refuse this person is not offered.
  const groups = SETTINGS_GROUPS.map((g) => ({ key: g.key, items: g.items.filter((i) => linkOpens(view, i.href)) })).filter((g) => g.items.length > 0);
  // The longest address wins: /settings/integrations/partners is Partners, not Integrations too.
  const current = SETTINGS_GROUPS.flatMap((g) => g.items.map((i) => i.href as string))
    .filter((h) => pathname === h || pathname.startsWith(`${h}/`)).sort((a, b) => b.length - a.length)[0];
  return (
    <nav aria-label="Settings" className="-mx-4 overflow-x-auto border-b border-line px-4 lg:mx-0 lg:overflow-visible lg:border-0 lg:px-0">
      <div className="flex gap-4 lg:flex-col lg:gap-3">
        {groups.map((g) => (
          <div key={g.key} data-settings-group={g.key} className="flex items-center gap-1 lg:flex-col lg:items-stretch">
            <p id={`settings-${g.key}`} className="whitespace-nowrap text-xs font-semibold text-ink-muted lg:px-3 lg:pb-1">{t(`settingsnav.group_${g.key}`)}</p>
            <ul aria-labelledby={`settings-${g.key}`} className="flex gap-1 lg:flex-col">
              {g.items.map((it) => {
                const active = current === it.href;
                return (
                  <li key={it.href}>
                    <Link href={it.href} aria-current={active ? "page" : undefined}
                      className={cx(
                        "flex min-h-10 items-center whitespace-nowrap px-3 text-sm lg:flex-col lg:items-start lg:justify-center lg:whitespace-normal lg:rounded-md lg:py-1.5",
                        "border-b-2 lg:border-b-0 lg:border-l-2",
                        active ? "border-accent font-semibold text-ink lg:bg-surface" : "border-transparent text-ink-muted hover:text-ink lg:hover:bg-surface-sunken",
                      )}>
                      <span>{t(`settingsnav.${it.key}`)}</span>
                      <span className="hidden text-xs font-normal text-ink-faint lg:block">{t(`settingsnav.${it.key}_hint`)}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </div>
    </nav>
  );
}
