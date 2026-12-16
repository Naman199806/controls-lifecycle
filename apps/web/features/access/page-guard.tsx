"use client";
/**
 * Brief 230: the page guard around every page. It learns who is looking, then shows the page, shows it read-only, or
 * says who to ask. Pages everyone opens render at once; the rest wait, so nothing restricted flashes by. If the answer
 * can't be fetched the page renders and the server, which checks the same matrix, decides.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Button, Card, Skeleton } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { usePersona } from "@/features/personas/persona-provider";
import { useTenant } from "@/features/tenants/tenant-provider";
import { API_CONFIGURED } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { demoView, getAccess, requestAccess, type AccessRequested } from "./api";
import { accessForPath, isWriteLabel, openToAll, pageForPath, type AccessView } from "./logic";
import { setAccessView } from "./store";

/** The viewer: computed from the persona switcher in the demo, else asked of the server. */
function useViewer(needed: boolean): { view: AccessView | null; failed: boolean } {
  const { profile } = usePersona();
  const { active, userId } = useTenant();
  const [fetched, setFetched] = useState<{ for: string; view: AccessView | null } | null>(null);
  const who = `${userId}:${active?.id}:${profile?.persona}`;
  const demo = useMemo(() => (!API_CONFIGURED && profile ? demoView(profile) : null), [profile]);

  useEffect(() => {
    if (!API_CONFIGURED || !needed || !userId) return;
    let live = true;
    getAccess().then(
      (view) => { if (live) setFetched({ for: who, view }); },
      () => { if (live) setFetched({ for: who, view: null }); },
    );
    return () => { live = false; };
  }, [needed, userId, who]);

  const view = API_CONFIGURED ? fetched?.view ?? null : demo;
  useEffect(() => { if (view) setAccessView(view); }, [view]);
  return { view, failed: API_CONFIGURED && !!fetched && fetched.for === who && !fetched.view };
}

export function PageGuard({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "/";
  const key = pageForPath(pathname);
  const { view, failed } = useViewer(key !== null);
  const found = key && view ? accessForPath(pathname, view) : null;
  const waiting = !!key && !view && !failed && !openToAll(key);

  if (waiting) {
    return (
      <div role="status" aria-label="Checking your access" className="space-y-3">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (found?.access === "none") return <NoAccess key={pathname} pageKey={found.key} label={found.label} adminName={view!.adminName} />;
  return <ReadOnly on={found?.access === "read-only"}>{children}</ReadOnly>;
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
