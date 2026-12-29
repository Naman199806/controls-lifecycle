"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cx } from "@/components/ui/primitives";
import { STAFF_PAGES } from "./settings-groups";

/** Brief 270: every platform-admin page is one click from the others (several had no link at all). */
const ITEMS = [
  { href: "/admin/pilots", label: "Pilots" },
  { href: "/admin/pilot-command", label: "Pilot command" },
  { href: "/go-live/pilots", label: "Pilot health" },
  { href: "/admin/design-partners", label: "Design partners" },
  { href: "/admin/pipeline", label: "Pipeline" },
  { href: "/admin/adoption-funnel", label: "Adoption funnel" },
  { href: "/admin/nudges", label: "Nudges" },
  { href: "/admin/health", label: "Health checks" },
  { href: "/admin/ops", label: "Ops status" },
  { href: "/admin/collectors", label: "Collectors" },
  { href: "/admin/go-live", label: "Platform doctor" },
  ...STAFF_PAGES,
] as const;

export function AdminNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Admin" className="-mx-4 mb-4 overflow-x-auto border-b border-line px-4 md:mx-0 md:px-0">
      <ul className="flex gap-1">
        {ITEMS.map((it) => {
          const active = pathname === it.href || pathname.startsWith(`${it.href}/`);
          return (
            <li key={it.href}>
              <Link href={it.href} aria-current={active ? "page" : undefined}
                className={cx("flex min-h-10 items-center whitespace-nowrap border-b-2 px-3 text-sm",
                  active ? "border-accent font-semibold text-ink" : "border-transparent text-ink-muted hover:text-ink")}>
                {it.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
