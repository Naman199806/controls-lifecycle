"use client";
/** Settings › Integrations › Live connections › Test on one machine (brief 374), for the connection in ?id=. */
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ConnectionsView } from "@/features/connections/connections-view";
import { MachineTestPage } from "@/features/machine-test/page-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { MayRead, NotForYou } from "@/features/access/may-read";

function Content() {
  const id = useSearchParams().get("id");
  return id ? <MachineTestPage key={id} connectionId={id} /> : <ConnectionsView />;
}

export default function TestOnOneMachinePage() {
  return <MayRead read="/connections" otherwise={<NotForYou />}><Suspense fallback={<SkeletonRows rows={4} />}><Content /></Suspense></MayRead>;
}
