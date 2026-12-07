import Link from "next/link";

export interface Crumb { label: string; href?: string }

/** Plant › Line › Machine trail. The last crumb is the current page and is not a link. */
export function Breadcrumbs({ items }: { items: Crumb[] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-2 text-xs text-ink-muted">
      <ol className="flex flex-wrap items-center gap-1">
        {items.map((c, i) => (
          <li key={i} className="flex items-center gap-1">
            {i > 0 && <span aria-hidden className="text-ink-faint">›</span>}
            {c.href && i < items.length - 1
              ? <Link className="hover:text-ink hover:underline" href={c.href}>{c.label}</Link>
              : <span aria-current={i === items.length - 1 ? "page" : undefined} className="text-ink">{c.label}</span>}
          </li>
        ))}
      </ol>
    </nav>
  );
}
