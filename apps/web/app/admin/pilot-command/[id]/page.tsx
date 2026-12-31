"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { PilotCommandView } from "@/features/pilot-command/page-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { MayRead, NotForYou } from "@/features/access/may-read";

function Inner() {
  const { id } = useParams<{ id: string }>();
  return <MayRead read="/admin/pilot-command" otherwise={<NotForYou why="staff" />}><PilotCommandView planId={id} /></MayRead>;
}

export default function PilotCommandPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><Inner /></Suspense>;
}
