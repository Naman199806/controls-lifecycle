"use client";
/** Brief 288: a "How this works" link for empty states. It opens the page's own help panel, on one task if given. */
import Link from "next/link";
import { helpHref } from "./pages";

export function HelpLink({ route, taskId, children = "How this works" }: { route: string; taskId?: string; children?: React.ReactNode }) {
  return <Link href={helpHref(route, taskId)} data-help-link className="inline-flex min-h-11 items-center text-sm text-accent-strong underline md:min-h-9">{children}</Link>;
}
