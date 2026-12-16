"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { DepartmentView } from "@/features/my-team/department-views";
import { SkeletonRows } from "@/features/plants/skeleton-list";

/** /departments/<id>: one department (brief 226). Its work queue is brief 227's, under ./work. */
function Department() {
  const { id } = useParams<{ id: string }>();
  return <DepartmentView departmentId={id} />;
}

export default function DepartmentPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Department /></Suspense>;
}
