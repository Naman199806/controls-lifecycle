"use client";
/**
 * The one place the shell asks "may this person open this page?" (brief 231). It combines brief 230's access matrix
 * (`useCanOpen` from features/access, true until the viewer's access is known) with the admin-only check.
 */
import { useCallback, useMemo } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { useCanOpen as useAccessCanOpen } from "@/features/access/store";
import { defaultCanOpen, type CanOpen } from "./logic";

export function useCanOpen(): CanOpen {
  const { admin } = usePersona();
  const adminCheck = useMemo(() => defaultCanOpen(admin), [admin]);
  const matrix = useAccessCanOpen();
  return useCallback((key: string) => adminCheck(key) && matrix(key), [adminCheck, matrix]);
}
