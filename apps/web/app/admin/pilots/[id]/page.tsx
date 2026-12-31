"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { PilotWeekPage } from "@/features/pilot-week/pilot-week-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { MayRead, NotForYou } from "@/features/access/may-read";

function Inner() {
  const { id } = useParams<{ id: string }>();
  return <MayRead read="/admin/pilots" otherwise={<NotForYou why="staff" />}><PilotWeekPage planId={id} /></MayRead>;
}

export default function PilotWeekAdminPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><Inner /></Suspense>;
}
