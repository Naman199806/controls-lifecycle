"use client";
/** /departments/{key}/work: a department's queue (brief 227). The id is the department key from docs/org-contract.md.
 *  The key comes from this page's own `params`, not `useParams()`: Next keeps a left page alive (cacheComponents), and
 *  `useParams()` then answers for the page you went to, so this one called notFound() and Back showed a 404 box. */
import { notFound } from "next/navigation";
import { Suspense, use } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { DepartmentQueue } from "@/features/department-work/department-queue";
import { isDepartment } from "@/features/department-work/logic";

type Params = Promise<{ id: string }>;

function Queue({ params }: { params: Params }) {
  const { id } = use(params);
  if (!isDepartment(id)) notFound();
  return <DepartmentQueue key={id} department={id} />;
}

export default function DepartmentWorkPage({ params }: { params: Params }) {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><Queue params={params} /></Suspense>
    </ErrorBoundary>
  );
}
