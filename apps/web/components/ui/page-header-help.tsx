"use client";
/** Brief 191: the "?" in the page header (the panel itself lives in features/help). Suspense: it reads the path. */
import { Suspense } from "react";
import { HelpButton } from "@/features/help/help-panel";

export function PageHeaderHelp() {
  return <Suspense fallback={null}><HelpButton /></Suspense>;
}
