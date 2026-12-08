"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { getRfq } from "@/features/sourcing/api";
import { DEMO_REPLY } from "@/features/sourcing/demo-data";
import { sourcingHref } from "@/features/sourcing/logic";
import { RfqHeaderBits, RfqView } from "@/features/sourcing/rfq-view";
import type { Rfq } from "@/features/sourcing/types";
import { API_CONFIGURED } from "@/lib/api";

function RfqInner() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const [rfq, setRfq] = useState<Rfq | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    getRfq(id).then((r) => { if (live) { setRfq(r); setError(null); } }, (e) => { if (live) setError(e); });
    return () => { live = false; };
  }, [id, tick]);
  // sample data: ?paste=1 fills the reply box with the sample supplier reply
  const preset = !API_CONFIGURED && params.get("paste") === "1" && id === DEMO_REPLY.rfq_id
    ? { supplier_id: DEMO_REPLY.supplier_id, text: DEMO_REPLY.text } : null;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Sourcing", href: sourcingHref(rfq?.line_id) }, ...(rfq?.line_name ? [{ label: rfq.line_name, href: sourcingHref(rfq.line_id) }] : []), { label: rfq?.ref ?? "Request for quote" }]} />
      <PageHeader title={rfq?.title ?? "Request for quote"} description={rfq ? <RfqHeaderBits rfq={rfq} /> : undefined}
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      {error != null ? <ErrorNotice error={error} />
        : !rfq ? <SkeletonRows rows={6} label="Loading the request for quote" />
          : <RfqView rfq={rfq} onChanged={setRfq} onReload={() => setTick((t) => t + 1)} preset={preset} />}
    </div>
  );
}

export default function RfqPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><RfqInner /></Suspense>;
}
