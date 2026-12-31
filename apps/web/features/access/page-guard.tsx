"use client";
/**
 * Brief 230: the page guard around every page. It learns who is looking, then shows the page, shows it read-only, or
 * says who to ask. Pages everyone opens render at once; the rest wait, so nothing restricted flashes by. If the answer
 * can't be fetched the page renders and the server, which checks the same matrix, decides.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { Button, Card } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageSkeleton, type PageShape } from "@/components/ui/skeleton";
import { usePersona } from "@/features/personas/persona-provider";
import { useTenant } from "@/features/tenants/tenant-provider";
import { API_CONFIGURED } from "@/lib/api";
import { getActiveTenantId } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { AUTH_ENABLED } from "@/lib/auth/config";
import { isPublicPath } from "@/lib/auth/paths";
import { needsOnboarding } from "@/features/tenants/logic";
import { gateForPath } from "@/features/write-access/logic";
import { Needs } from "@/features/write-access/needs";
import { demoView, requestAccess, type AccessRequested } from "./api";
import { accessForPath, isWriteLabel, linkOpens, openToAll, pageForPath, type AccessView } from "./logic";
import { NotForYou } from "./may-read";
import { setAccessView } from "./store";
import { cache, viewFor } from "./viewer";

const SHAPES: Record<string, PageShape> = { home: "cards", "my-lines": "cards", me: "tiles", "my-line": "detail", plant: "detail", tickets: "list" };

/**
 * The viewer: computed from the persona switcher in the demo, else asked of the server. The last answer of this browser
 * session is used at once (brief 239) and refreshed behind the page.
 */
function useViewer(needed: boolean, pathname: string): { view: AccessView | null; failed: boolean } {
  const { profile } = usePersona();
  const { active, userId } = useTenant();
  const [failedFor, setFailedFor] = useState<string | null>(null);
  const tenant = active?.id ?? (typeof window === "undefined" ? null : getActiveTenantId());
  const cacheKey = userId ? `${userId}:${tenant}` : null;
  const persona = profile?.persona;
  const asked = useRef<{ key: string; persona: string | undefined } | null>(null);

  const demo = useMemo(() => (!API_CONFIGURED && profile ? demoView(profile) : null), [profile]);
  const cached = useSyncExternalStore(cache.subscribe, () => (cacheKey ? cache.read(cacheKey) : null), () => null);

  useEffect(() => {
    if (!needed) asked.current = null;
    if (!API_CONFIGURED || !needed || !cacheKey) return;
    // Brief 384: the persona arriving after the question is not a reason to ask again; a changed one is.
    const before = asked.current;
    asked.current = { key: cacheKey, persona };
    const changed = before?.key === cacheKey && before.persona !== undefined && before.persona !== persona;
    viewFor(cacheKey, pathname, changed).then(
      () => setFailedFor(null),
      () => setFailedFor(cacheKey),
    );
  }, [needed, cacheKey, persona, pathname]);

  // Hovering or focusing a menu link gets the answer ready before the click.
  useEffect(() => {
    if (!API_CONFIGURED || !cacheKey) return;
    const ready = (e: Event) => {
      const href = (e.target as Element | null)?.closest?.('nav a[href^="/"]')?.getAttribute("href");
      if (href && pageForPath(href) && !cache.read(cacheKey)) cache.load(cacheKey).catch(() => {});
    };
    document.addEventListener("pointerover", ready, { passive: true });
    document.addEventListener("focusin", ready);
    return () => { document.removeEventListener("pointerover", ready); document.removeEventListener("focusin", ready); };
  }, [cacheKey]);

  const view = API_CONFIGURED ? cached : demo;
  useEffect(() => { if (view) setAccessView(view); }, [view]);
  return { view, failed: API_CONFIGURED && !view && failedFor !== null && failedFor === cacheKey };
}

/**
 * Brief 384: a page behind sign-in starts asking once it is known who asks and for which company, so nothing goes out to
 * be refused. A browser that remembers this person's company does not wait for the list. Once open, it stays open: a
 * session that ends mid-work is brief 330's business.
 */
function useOpen(pathname: string): boolean {
  const { ready, user } = useAuth();
  const { known, tenants } = useTenant();
  const gated = AUTH_ENABLED && !isPublicPath(pathname) && needsOnboarding([], pathname);
  const now = ready && (!user || (known && tenants?.length !== 0));
  const [opened, setOpened] = useState(false);
  if (now && !opened) setOpened(true);
  return !gated || opened || now;
}

export function PageGuard({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "/";
  const open = useOpen(pathname);
  // A public page is opened by its token or by anyone: there is no viewer to ask about.
  const key = !open || (AUTH_ENABLED && isPublicPath(pathname)) ? null : pageForPath(pathname);
  const { view, failed } = useViewer(key !== null, pathname);
  const found = key && view ? accessForPath(pathname, view) : null;
  const waiting = !!key && !view && !failed && !openToAll(key);

  if (!open) return <PageSkeleton shape="list" heading />;
  if (waiting) return <PageSkeleton shape={SHAPES[key] ?? "list"} label="Checking your access" heading />;
  // Brief 392: the Admin pages are Racklore staff's; an address opened by hand gets the one sentence.
  if (key === "admin" && view?.refused) return linkOpens(view, "/admin") ? <>{children}</> : <NotForYou why="staff" />;
  if (found?.access === "none") return <NoAccess key={pathname} pageKey={found.key} label={found.label} adminName={view!.adminName} />;
  return <ReadOnly on={found?.access === "read-only"}><Needs action={gateForPath(pathname)}>{children}</Needs></ReadOnly>;
}

/**
 * On a read-only page the controls that change something are hidden: anything marked `data-write`, and buttons whose
 * label says so (`data-read-ok` keeps one). The server refuses the writes either way.
 */
function ReadOnly({ on, children }: { on: boolean; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const root = ref.current;
    if (!root || !on) return;
    const sweep = () => {
      for (const el of root.querySelectorAll<HTMLElement>('button, input[type="submit"], a[href$="/new"], [data-write]')) {
        if (el.hidden || el.closest("[data-read-ok]") || el.getAttribute("role") === "tab") continue;
        const label = el.getAttribute("aria-label") ?? (el instanceof HTMLInputElement ? el.value : el.textContent);
        if (el.hasAttribute("data-write") || isWriteLabel(label)) { el.hidden = true; el.dataset.roHidden = ""; }
      }
    };
    sweep();
    const watch = new MutationObserver(sweep);
    watch.observe(root, { childList: true, subtree: true });
    return () => {
      watch.disconnect();
      for (const el of root.querySelectorAll<HTMLElement>("[data-ro-hidden]")) { el.hidden = false; delete el.dataset.roHidden; }
    };
  }, [on]);

  return (
    <>
      {on && (
        <p data-read-only-note className="mb-3 rounded-md border border-line bg-surface px-3 py-2 text-sm">
          Read only: you can look at this page but not change it.
        </p>
      )}
      <div ref={ref} className="contents" data-access={on ? "read-only" : "open"}>{children}</div>
    </>
  );
}

function NoAccess({ pageKey, label, adminName }: { pageKey: string; label: string; adminName: string }) {
  const { user } = useAuth();
  const [sent, setSent] = useState<AccessRequested | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const ask = async () => {
    setBusy(true);
    setError(null);
    try { setSent(await requestAccess(pageKey, user?.email ?? "", adminName)); }
    catch (e) { setError(e); }
    finally { setBusy(false); }
  };

  return (
    <Card data-no-access={pageKey} className="mx-auto max-w-xl space-y-3 p-6">
      <h1 className="text-lg font-semibold">You don’t have access to {label}</h1>
      <p>Ask {adminName}.</p>
      {sent ? (
        <p role="status">
          {sent.number === null
            ? `Sample data: in your plant this makes a ticket for ${sent.admin_name}.`
            : `${sent.already ? "You already asked." : "Request sent."} Ticket ${sent.number} is with ${sent.admin_name}.`}
        </p>
      ) : (
        <Button variant="primary" onClick={() => void ask()} disabled={busy}>{busy ? "Sending…" : "Request access"}</Button>
      )}
      {error ? <ErrorNotice error={error} /> : null}
      <p><Link href="/" className="underline">Back to Home</Link></p>
    </Card>
  );
}
