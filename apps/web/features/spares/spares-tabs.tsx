"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { cx } from "@/components/ui/primitives";
import { BOOK_TABS, BookView, type BookTab } from "./book-view";
import { SparesView } from "./spares-view";

/** /spares: the buy list (brief 61) plus spares for each line (brief 198), as tabs on one page. */
export function SparesTabs() {
  const q = useSearchParams();
  const tab = BOOK_TABS.find((t) => t.id === q.get("tab"))?.id as BookTab | undefined;
  const plant = q.get("plant");
  return (
    <div className="mx-auto max-w-[1400px]">
      <nav aria-label="Spares sections" className="-mx-1 mb-4 flex gap-1 overflow-x-auto border-b border-line pb-2">
        {[{ id: "buy", label: "Buy list" }, ...BOOK_TABS].map((t) => {
          const on = (t.id === "buy" && !tab) || t.id === tab;
          const href = t.id === "buy" ? "/spares" : `/spares?tab=${t.id}${plant ? `&plant=${encodeURIComponent(plant)}` : ""}`;
          return (
            <Link key={t.id} href={href} aria-current={on ? "page" : undefined}
              className={cx("flex h-10 shrink-0 items-center rounded-md px-3 text-sm md:h-8",
                on ? "bg-accent-soft font-medium text-accent-strong" : "text-ink-muted hover:bg-surface-sunken hover:text-ink")}>
              {t.label}
            </Link>
          );
        })}
      </nav>
      {tab ? <BookView tab={tab} plant={plant} order={q.get("order")} /> : <SparesView mock={q.get("mock")} plant={plant} />}
    </div>
  );
}
