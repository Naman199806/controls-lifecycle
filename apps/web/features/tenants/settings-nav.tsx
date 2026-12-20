"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cx } from "@/components/ui/primitives";

const ITEMS = [
  { href: "/settings/guide", label: "Set up a plant", hint: "Step by step, from zero" },
  { href: "/settings/team", label: "Team", hint: "Members and invites" },
  { href: "/settings/org", label: "Org", hint: "Departments and reporting lines" },
  { href: "/settings/lines", label: "My lines", hint: "Lines you own" },
  { href: "/settings/api-keys", label: "API keys", hint: "Collector and scripts" },
  { href: "/settings/developers", label: "Developers", hint: "API, webhooks, examples" },
  { href: "/settings/company", label: "Company", hint: "Name and ID" },
  { href: "/settings/integrations", label: "Integrations", hint: "MaintainX, Fiix, live data" },
  { href: "/settings/integrations/connections", label: "Live connections", hint: "OPC UA, MQTT, historians" },
  { href: "/settings/integrations/partners", label: "Partners", hint: "Copia, SPARETECH" },
  { href: "/settings/plan", label: "Plan", hint: "Pilot, quotes, integrator" },
  { href: "/settings/focus", label: "Pilot focus", hint: "Five things on screen" },
  { href: "/settings/references", label: "References", hint: "Stories and reference calls" },
  { href: "/settings/case-studies", label: "Case studies", hint: "Pilot results the plant approves" },
  { href: "/settings/loss-tree", label: "Loss tree", hint: "Reasons and fault codes" },
  { href: "/settings/kpis", label: "KPI library", hint: "Formulas and data status" },
  { href: "/settings/permissions", label: "Permissions", hint: "Who can do what" },
  { href: "/settings/access", label: "Page access", hint: "Widen who can open a page" },
  { href: "/settings/ai-usage", label: "AI usage", hint: "Calls, cost and limits" },
  { href: "/settings/product-analytics", label: "Product analytics", hint: "What the app measures" },
  { href: "/settings/links", label: "Links", hint: "Board and guest links" },
  { href: "/settings/audit", label: "Audit trail", hint: "Who did what, when" },
  { href: "/settings/notifications", label: "Notifications", hint: "Reports and alerts" },
  { href: "/settings/security", label: "Security", hint: "SSO, export, deletion" },
] as const;

/** Settings sub-nav: a vertical list on desktop, a scrollable tab row on phones. */
export function SettingsNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Settings" className="-mx-4 overflow-x-auto border-b border-line px-4 md:mx-0 md:overflow-visible md:border-0 md:px-0">
      <ul className="flex gap-1 md:flex-col">
        {ITEMS.map((it) => {
          const active = pathname === it.href || pathname.startsWith(`${it.href}/`);
          return (
            <li key={it.href}>
              <Link href={it.href} aria-current={active ? "page" : undefined}
                className={cx(
                  "flex min-h-10 items-center whitespace-nowrap px-3 text-sm md:flex-col md:items-start md:justify-center md:rounded-md md:py-1.5",
                  "border-b-2 md:border-b-0 md:border-l-2",
                  active ? "border-accent font-semibold text-ink md:bg-surface" : "border-transparent text-ink-muted hover:text-ink md:hover:bg-surface-sunken",
                )}>
                <span>{it.label}</span>
                <span className="hidden text-xs font-normal text-ink-faint md:block">{it.hint}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
