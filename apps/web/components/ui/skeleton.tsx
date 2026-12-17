/** Brief 239: placeholders shaped like the page that is coming, tall enough that nothing below them jumps. */
import { cx, Skeleton } from "./primitives";

export type PageShape = "cards" | "tiles" | "list" | "table" | "detail";

const box = "rounded-lg border border-line bg-surface p-4";
const n = (count: number) => Array.from({ length: count }, (_, i) => i);

function Body({ shape }: { shape: PageShape }) {
  if (shape === "cards") {
    return (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {n(6).map((i) => <div key={i} className={cx(box, "space-y-3")}><Skeleton className="h-5 w-1/2" /><Skeleton className="h-9 w-1/3" /><Skeleton className="h-16 w-full" /></div>)}
      </div>
    );
  }
  if (shape === "tiles") {
    return (
      <>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{n(4).map((i) => <div key={i} className={cx(box, "space-y-2")}><Skeleton className="h-4 w-2/3" /><Skeleton className="h-7 w-1/2" /></div>)}</div>
        <div className="grid gap-4 md:grid-cols-3">{n(3).map((i) => <Skeleton key={i} className="h-40" />)}</div>
      </>
    );
  }
  if (shape === "detail") {
    return (
      <>
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-20 w-full" />
        <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]"><Skeleton className="h-56" /><Skeleton className="h-56" /></div>
      </>
    );
  }
  return (
    <div className={cx(box, "space-y-4")}>
      {n(8).map((i) => (
        <div key={i} className="flex gap-3">
          <Skeleton className="h-5 w-1/2" /><Skeleton className="h-5 flex-1" />{shape === "table" && <Skeleton className="h-5 w-24" />}
        </div>
      ))}
    </div>
  );
}

/** A page still loading. `heading` also holds the place of the title, when the page has not drawn its own. */
export function PageSkeleton({ shape = "list", label = "Loading", heading = false }: { shape?: PageShape; label?: string; heading?: boolean }) {
  return (
    <div role="status" aria-live="polite" data-skeleton={shape} className="min-h-[75vh] space-y-4">
      <span className="sr-only">{label}</span>
      {heading && <div className="space-y-2"><Skeleton className="h-8 w-64" /><Skeleton className="h-4 w-96 max-w-full" /></div>}
      <Body shape={shape} />
    </div>
  );
}
