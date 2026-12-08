"use client";
/**
 * Machine › Knowledge › Notes: PLACEHOLDER from brief 104 (tab and route only). Brief 106 replaces this page with the
 * editable, versioned machine knowledge (notes, known issues and fixes, settings, tips, contacts) and drawings.
 */
import Link from "next/link";
import { Suspense } from "react";
import { EmptyState } from "@/components/ui/primitives";
import { MachinePage } from "@/features/machines/machine-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";

export default function MachineKnowledgePage() {
  return (
    <Suspense fallback={<SkeletonRows rows={4} />}>
      <MachinePage title="Knowledge" description="What the team knows about this machine: notes, known issues and fixes, settings, tips and drawings.">
        {({ machine }) => (
          <EmptyState title="Machine knowledge is coming"
            body="Editable notes with version history and drawings arrive here soon. Until then, manuals and SOPs are one tab over."
            action={<Link className="text-sm text-accent-strong hover:underline" href={`/machines/${encodeURIComponent(machine.id)}/manuals`}>Open manuals</Link>} />
        )}
      </MachinePage>
    </Suspense>
  );
}
