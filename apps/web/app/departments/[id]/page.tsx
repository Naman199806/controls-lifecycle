"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { DepartmentView } from "@/features/my-team/department-views";

/** /departments/<id>: one department (brief 226). Its work queue is brief 227's, under ./work. */
export default function DepartmentPage() {
  const { id } = useParams<{ id: string }>();
  return <Suspense fallback={null}><DepartmentView departmentId={id} /></Suspense>;
}
