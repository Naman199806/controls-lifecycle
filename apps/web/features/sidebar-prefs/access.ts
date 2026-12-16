"use client";
/**
 * The one place the shell asks "may this person open this page?" (brief 231). Until brief 230's `canOpen` is merged it
 * only hides admin pages from people known not to be admins. To integrate: return 230's `canOpen` from here.
 */
import { useMemo } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { defaultCanOpen, type CanOpen } from "./logic";

export function useCanOpen(): CanOpen {
  const { admin } = usePersona();
  return useMemo(() => defaultCanOpen(admin), [admin]);
}
