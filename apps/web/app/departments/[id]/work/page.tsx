"use client";
/** /departments/{key}/work: a department's queue (brief 227). The id is the department key from docs/org-contract.md. */
import { notFound, useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { DepartmentQueue } from "@/features/department-work/department-queue";
import { isDepartment } from "@/features/department-work/logic";

function Queue() {
  const { id } = useParams<{ id: string }>();
  if (!isDepartment(id)) notFound();
  return <DepartmentQueue key={id} department={id} />;
}

export default function DepartmentWorkPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><Queue /></Suspense>
    </ErrorBoundary>
  );
}
