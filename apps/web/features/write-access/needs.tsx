"use client";
/**
 * Brief 328: `<Needs action="…">` around controls that change something. A person who may not is shown them switched off,
 * with who can, so no button ends in a refusal. In the sample (no API) everything is on unless `sample-allowed` in
 * localStorage lists what is.
 */
import { createContext, useCallback, useContext, useEffect, useSyncExternalStore, type ReactNode } from "react";
import { getPermissions } from "@/features/permissions/api";
import type { PermissionsView } from "@/features/permissions/types";
import { useTenant } from "@/features/tenants/tenant-provider";
import { API_CONFIGURED } from "@/lib/api";
import { mayDo, whoCan } from "./logic";

/** The action an outer `<Needs>` has already said no to, so a card inside it does not repeat the note. */
const Said = createContext<string | null>(null);

const views = new Map<string, PermissionsView>();
const asked = new Set<string>();
const listeners = new Set<() => void>();
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };

async function load(key: string): Promise<void> {
  if (asked.has(key)) return;
  asked.add(key);
  try {
    let view = await getPermissions();
    if (!API_CONFIGURED) view = { ...view, me: { ...view.me, allowed: JSON.parse(window.localStorage.getItem("sample-allowed") ?? "[]") as string[] } };
    if (!Array.isArray(view?.me?.allowed)) return;
    views.set(key, view);
    for (const l of listeners) l();
  } catch {
    asked.delete(key);                      // ask again next time; the server still checks
  }
}

/** `allowed` is true until the answer is known. */
export function useMayChange(action: string | null): { allowed: boolean; who: string } {
  const { active, userId } = useTenant();
  const key = `${userId ?? "sample"}:${active?.id ?? ""}`;
  const view = useSyncExternalStore(subscribe, useCallback(() => views.get(key) ?? null, [key]), () => null);
  useEffect(() => {
    // The sample with no role set has everything on: nothing to ask.
    if (action && (API_CONFIGURED ? userId : window.localStorage.getItem("sample-allowed") !== null)) void load(key);
  }, [action, key, userId]);
  if (!action || !view || mayDo(view, action)) return { allowed: true, who: "" };
  return { allowed: false, who: whoCan(view, action) };
}

/** `hide` drops the controls instead of switching them off. `block` for a card or form: it then keeps the parent's spacing. */
export function Needs({ action, hide = false, block = false, children }:
  { action: string | null; hide?: boolean; block?: boolean; children: ReactNode }) {
  const { allowed, who } = useMayChange(action);
  const said = useContext(Said);
  // The fieldset is always there so that learning the answer does not remount (and empty) a form being typed in.
  return (
    <>
      {!allowed && said !== action && <p data-needs={action} className="mb-2 rounded-md border border-line bg-surface px-3 py-2 text-sm">{who}</p>}
      {!allowed && hide ? null : (
        <Said.Provider value={allowed ? said : action}>
          <fieldset disabled={!allowed} className={block ? "block min-w-0" : "contents"}>{children}</fieldset>
        </Said.Provider>
      )}
    </>
  );
}

/**
 * Floor work (a fix, a handover) on a page that is read-only for this person: the server lets everyone but a company
 * viewer do it, so its buttons stay (brief 345: an operator could fill in a handover and had no way to send it).
 */
export function FloorWork({ children }: { children: ReactNode }) {
  const { active } = useTenant();
  return <div className="min-w-0" data-read-ok={active?.role !== "viewer" || undefined}>{children}</div>;
}
