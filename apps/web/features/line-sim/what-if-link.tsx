"use client";
import Link from "next/link";
import { useLocale } from "@/lib/i18n/current-locale";
import { tryHref, WHAT_IF_TEXT } from "./entry-link";

/** "What if this stopped less?" for one machine, with the stop already chosen when the caller knows it. */
export function WhatIfLink({ lineId, machineId, reason, className }: {
  lineId: string; machineId?: string | null; reason?: string | null; className?: string;
}) {
  const { locale } = useLocale();
  return (
    <Link data-what-if href={tryHref(lineId, machineId, reason)}
      className={className ?? "inline-flex min-h-11 items-center text-sm font-semibold text-ink underline underline-offset-2"}>
      {WHAT_IF_TEXT[locale]}
    </Link>
  );
}
