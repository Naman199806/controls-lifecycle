"use client";
/** /embed/scan/{floor tag}: a machine's QR label scanned on a CMMS tablet set up at /embed/tablet. Opens that
 *  machine's embed panel when the tablet's line token covers it; otherwise falls back to the floor app. */
import { BarePage } from "@/components/shell/bare-page";
import { useParams, useRouter } from "next/navigation";
import { Suspense, useEffect } from "react";
import { scanLabel } from "@/features/embed/api";
import { embedPath } from "@/features/embed/logic";
import { loadTabletToken } from "@/features/embed/tablet";

function Go() {
  const { tag } = useParams<{ tag: string }>();
  const router = useRouter();
  useEffect(() => {
    const token = loadTabletToken();
    const floor = `/floor?t=${encodeURIComponent(tag)}`;
    if (!token) { router.replace(floor); return; }
    scanLabel(tag, token).then((r) => router.replace(embedPath("machine", r.machine_id, token)), () => router.replace(floor));
  }, [router, tag]);
  return <main data-bare-page className="min-h-screen bg-canvas p-4 text-sm text-ink"><BarePage />Opening the machine…</main>;
}

export default function EmbedScanPage() {
  return <Suspense fallback={<main data-bare-page className="min-h-screen bg-canvas"><BarePage /></main>}><Go /></Suspense>;
}
