"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useMemo } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { readRfqPrefill, sourcingHref } from "@/features/sourcing/logic";
import { NewRfqForm } from "@/features/sourcing/new-rfq-form";

function NewRfqInner() {
  const params = useSearchParams();
  const key = params.toString();
  // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on the query string, not the params object
  const prefill = useMemo(() => readRfqPrefill((k) => params.get(k)), [key]);
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Sourcing", href: sourcingHref(prefill.line) }, { label: "New request for quote" }]} />
      <PageHeader title="New request for quote" description="Ask your suppliers for price, lead time, condition and warranty. You send it from your own mail." />
      <NewRfqForm key={key} prefill={prefill} />
    </div>
  );
}

export default function NewRfqPage() {
  return <Suspense fallback={<SkeletonRows rows={5} />}><NewRfqInner /></Suspense>;
}
