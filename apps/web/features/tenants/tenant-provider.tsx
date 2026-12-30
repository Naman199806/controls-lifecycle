"use client";
import { createContext, Suspense, useCallback, useContext, useEffect, useLayoutEffect, useState, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { setActiveTenantId } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { isPublicPath } from "@/lib/auth/paths";
import type { Tenant } from "@/lib/types";
import { myTenants } from "./api";
import { needsOnboarding, pickActiveTenant, TENANT_STORAGE_KEY } from "./logic";
import { MOCK_USER_ID } from "./mock-tenants";

interface TenantState {
  /** null while loading, or when the API cannot list tenants (API-key mode). */
  tenants: Tenant[] | null;
  active: Tenant | null;
  userId: string | null;
  /** The list has been asked for and answered (or refused) for this person. */
  resolved: boolean;
  /** Which company to act in is settled: resolved, or remembered by this browser for this person. */
  known: boolean;
  select: (id: string) => void;
  refresh: () => Promise<Tenant[] | null>;
}

const TenantContext = createContext<TenantState>({ tenants: null, active: null, userId: null, resolved: false, known: false, select: () => {}, refresh: async () => null });

function readStored(): string | null {
  try { return typeof window !== "undefined" ? window.localStorage.getItem(TENANT_STORAGE_KEY) : null; } catch { return null; }
}

/** Whose the remembered company is: another person on this browser must not start in it. */
const OWNER_KEY = `${TENANT_STORAGE_KEY}.user`;
function readOwner(): string | null {
  try { return typeof window !== "undefined" ? window.localStorage.getItem(OWNER_KEY) : null; } catch { return null; }
}

/** Loads the caller's tenants, keeps the chosen one in X-Tenant-ID, and sends a user with none to /onboarding. */
export function TenantProvider({ children }: { children: ReactNode }) {
  const { enabled, user, ready } = useAuth();
  // Set the header before any child effect fetches, so the first page load already uses the stored tenant.
  useState(() => { setActiveTenantId(readStored()); return null; });
  const [tenants, setTenants] = useState<Tenant[] | null>(null);
  // From the start the remembered one, so the page is not thrown away and asked again when the list arrives.
  const [activeId, setActiveId] = useState<string | null>(() => (enabled ? readStored() : null));
  const [resolvedFor, setResolvedFor] = useState<string | null>(null);
  const [onPublic, setOnPublic] = useState<boolean | null>(null);
  const router = useRouter();
  const signedIn = !enabled || (ready && !!user);
  const userId = enabled ? user?.id ?? null : MOCK_USER_ID;
  const resolved = userId !== null && resolvedFor === userId;
  const known = resolved || (userId !== null && activeId !== null && readOwner() === userId);
  // Brief 384: a public page shows nothing of a company, so none is asked about there.
  const wanted = signedIn && (!enabled || onPublic === false);

  const apply = useCallback((id: string | null) => {
    setActiveTenantId(id);
    setActiveId(id);
    try { if (id) window.localStorage.setItem(TENANT_STORAGE_KEY, id); } catch {}
  }, []);

  const refresh = useCallback(async () => {
    try {
      const list = await myTenants();
      setTenants(list);
      apply(pickActiveTenant(list, readStored()));
      setResolvedFor(userId);
      return list;
    } catch {
      setTenants(null); // e.g. 403 for an API key: no switcher, no onboarding redirect
      setResolvedFor(userId);
      return null;
    }
  }, [apply, userId]);

  useEffect(() => {
    if (!wanted) return;
    if (userId) try { window.localStorage.setItem(OWNER_KEY, userId); } catch {}
    let live = true;
    myTenants().then((list) => {
      if (!live) return;
      setTenants(list);
      apply(pickActiveTenant(list, readStored()));
      setResolvedFor(userId);
    }, () => { if (live) { setTenants(null); setResolvedFor(userId); } });
    return () => { live = false; };
  }, [wanted, userId, apply]);

  const select = useCallback((id: string) => { if (id !== activeId) { apply(id); router.refresh(); } }, [activeId, apply, router]);
  const active = tenants?.find((t) => t.id === activeId) ?? null;

  return (
    <TenantContext.Provider value={{ tenants, active, userId, resolved, known, select, refresh }}>
      <Suspense fallback={null}><Where onChange={setOnPublic} />{signedIn && <OnboardingGate tenants={tenants} />}</Suspense>
      {/* Remount the page on a tenant switch so every screen reloads its data for the new tenant. */}
      <div key={activeId ?? "none"} className="contents">{children}</div>
    </TenantContext.Provider>
  );
}

/** Whether this page is public. Separate so usePathname sits inside Suspense. */
function Where({ onChange }: { onChange: (isPublic: boolean) => void }) {
  const pathname = usePathname() ?? "/";
  useLayoutEffect(() => onChange(isPublicPath(pathname)), [pathname, onChange]);
  return null;
}

/** Sends a signed-in user with no company to /onboarding. Separate so usePathname sits inside Suspense. */
function OnboardingGate({ tenants }: { tenants: Tenant[] | null }) {
  const pathname = usePathname();
  const router = useRouter();
  useEffect(() => {
    if (needsOnboarding(tenants, pathname)) router.replace("/onboarding");
  }, [tenants, pathname, router]);
  return null;
}

export const useTenant = () => useContext(TenantContext);
