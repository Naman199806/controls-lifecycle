"use client";
/** The daily meeting is now the Handover page's daily view (brief 180). The old URL, with or without ?view=tv, redirects. */
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { legacyRedirect } from "@/features/shift/handover";

function Redirect() {
  const { id } = useParams<{ id: string }>();
  const view = useSearchParams().get("view");
  const router = useRouter();
  useEffect(() => { router.replace(legacyRedirect(id, view)); }, [router, id, view]);
  return <SkeletonRows rows={4} label="Opening the daily meeting" />;
}

export default function LineMeetingPage() {
  return <Suspense fallback={<SkeletonRows rows={4} />}><Redirect /></Suspense>;
}
