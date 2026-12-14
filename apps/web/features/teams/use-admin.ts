"use client";
import { usePersona } from "@/features/personas/persona-provider";
import { API_CONFIGURED } from "@/lib/api";

/** May this person change routing, teams and links? Owners and admins. Unknown (null) counts as yes in the offline demo only, never against the API. */
export function useIsAdmin(): boolean {
  const { admin } = usePersona();
  return admin === true || (admin === null && !API_CONFIGURED);
}
