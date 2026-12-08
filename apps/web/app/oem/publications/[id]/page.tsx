"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Skeleton } from "@/components/ui/primitives";
import { WithOrg } from "@/features/oem/org-context";
import { PublicationDetail } from "@/features/oem/publication-detail";

function Detail() {
  const { id } = useParams<{ id: string }>();
  return <WithOrg>{(_m, canWrite) => <PublicationDetail id={id} canWrite={canWrite} />}</WithOrg>;
}

export default function Page() {
  return <Suspense fallback={<Skeleton className="h-64" />}><Detail /></Suspense>;
}
