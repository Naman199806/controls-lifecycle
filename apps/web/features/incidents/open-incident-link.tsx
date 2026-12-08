"use client";
import { ButtonLink } from "@/components/ui/primitives";
import { newIncidentHref, type OpenFrom } from "./logic";

/** "Open incident" for a machine page, a troubleshoot answer, a live "faulted" tile or a downtime row: the form
 *  opens prefilled (machine, fault code, start time). See PR integration notes for where to place it. */
export function OpenIncidentLink({ label = "Open incident", size = "sm", ...from }: OpenFrom & { label?: string; size?: "sm" | "md" }) {
  return <ButtonLink href={newIncidentHref(from)} size={size}>{label}</ButtonLink>;
}
