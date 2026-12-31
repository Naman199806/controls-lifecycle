"use client";
/**
 * The one place the shell asks "may this person open this page?" (brief 231). It combines brief 230's access matrix
 * (`useCanOpen` from features/access, true until the viewer's access is known) with the admin-only check.
 */
import { useCallback, useMemo } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { linkOpens } from "@/features/access/logic";
import { useAccessView, useCanOpen as useAccessCanOpen } from "@/features/access/store";
import { API_CONFIGURED } from "@/lib/api";
import { defaultCanOpen, type CanOpen } from "./logic";
import { pageByKey } from "./pages";

export function useCanOpen(): CanOpen {
  const { admin } = usePersona();
  const adminCheck = useMemo(() => defaultCanOpen(admin), [admin]);
  const matrix = useAccessCanOpen();
  const view = useAccessView();
  return useCallback((key: string) => {
    // Brief 392: the Admin pages are Racklore staff's, whatever a person's role in their company.
    if (key === "admin" && API_CONFIGURED) return linkOpens(view, "/admin");
    const item = pageByKey(key)?.item;
    // A dynamic entry goes to my own record or department, not to the list at its `href`.
    return adminCheck(key) && matrix(key) && (!item || !!item.dynamic || linkOpens(view, item.href));
  }, [adminCheck, matrix, view]);
}

/** Racklore staff, known from the server's answer. */
export function useIsStaff(): boolean {
  const view = useAccessView();
  return API_CONFIGURED && linkOpens(view, "/admin");
}
