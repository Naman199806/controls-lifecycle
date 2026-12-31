"use client";
/**
 * Brief 386: a part of a page that reads something this person may not is not mounted. The part names the read it makes
 * (the route template, or the path where the plant matters) and the server's answer, `refused` on GET /access/me, says
 * whether to. No list lives here: the route still checks and still decides, and anything unknown is asked as before.
 */
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useT } from "@/lib/i18n/use-locale";
import { useTenant } from "@/features/tenants/tenant-provider";
import { API_CONFIGURED } from "@/lib/api";
import { getActiveTenantId } from "@/lib/api/client";
import { mayRead, type AccessView } from "./logic";
import { viewFor } from "./viewer";

/** Which reads may be asked, once the server has answered for this page; undefined until then. */
export function useReads(): ((read: string) => boolean) | undefined {
  const pathname = usePathname() ?? "/";
  const { active, userId, known, tenants } = useTenant();
  const tenant = active?.id ?? (typeof window === "undefined" ? null : getActiveTenantId());
  // Nobody to ask about (the demo, a key, a person with no company): the part asks as before.
  const nobody = !API_CONFIGURED || (known && (!userId || tenants?.length === 0));
  const who = !nobody && known && userId ? `${userId}:${tenant}` : null;
  const at = `${who} ${pathname}`;
  const [answer, setAnswer] = useState<{ at: string; view: AccessView | null } | null>(null);

  useEffect(() => {
    if (!who) return;
    let live = true;
    viewFor(who, pathname).then(
      (view) => { if (live) setAnswer({ at, view }); },
      () => { if (live) setAnswer({ at, view: null }); },
    );
    // Next keeps a page one has left mounted but hidden: forget its answer, so coming back asks again before any part does.
    return () => { live = false; setAnswer(null); };
  }, [who, pathname, at]);

  const answered = nobody || answer?.at === at;
  const view = nobody ? null : answer?.view ?? null;
  const may = useCallback((read: string) => mayRead(view, read), [view]);
  return answered ? may : undefined;
}

/** true or false once the server has answered for this page; undefined until then. */
export function useMayRead(read: string): boolean | undefined {
  return useReads()?.(read);
}

/** `children` only when `read` may be asked. `otherwise`: what stands there instead (nothing, for a small part). */
export function MayRead({ read, otherwise = null, loading = null, children }: { read: string; otherwise?: ReactNode; loading?: ReactNode; children: ReactNode }) {
  const may = useMayRead(read);
  return <>{may === undefined ? loading : may ? children : otherwise}</>;
}

/** The words that stand where a whole page would only have been refused. */
export function NotForYou({ why = "role" }: { why?: "role" | "staff" | "off" }) {
  const { t } = useT();
  return <p data-not-for-you={why} className="rounded-md border border-line bg-surface px-4 py-3 text-sm text-ink-muted">{t(`reads.${why}`)}</p>;
}
