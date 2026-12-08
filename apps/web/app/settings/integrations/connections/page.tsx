"use client";
/** Settings › Integrations › Live connections (brief 113): the list, or one connection's wizard with ?id=. */
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ListSkeleton } from "@/features/tenants/settings-ui";
import { ConnectionsView } from "@/features/connections/connections-view";
import { ConnectionWizard } from "@/features/connections/wizard";

function Content() {
  const id = useSearchParams().get("id");
  return id ? <ConnectionWizard key={id} id={id} /> : <ConnectionsView />;
}

export default function LiveConnectionsPage() {
  return <Suspense fallback={<ListSkeleton rows={4} label="Loading connections" />}><Content /></Suspense>;
}
