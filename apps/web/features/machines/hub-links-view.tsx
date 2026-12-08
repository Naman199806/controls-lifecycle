"use client";
/** A quiet row of hub cross-links (onboard, floor app, QR labels). Links only; read-only. */
import Link from "next/link";
import type { HubLink } from "./hub-links";

export function HubLinks({ links, label }: { links: HubLink[]; label: string }) {
  return (
    <nav aria-label={label} className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {links.map((l) => (
        <Link key={l.key} href={l.href} className="text-accent-strong hover:underline">{l.label}</Link>
      ))}
    </nav>
  );
}
