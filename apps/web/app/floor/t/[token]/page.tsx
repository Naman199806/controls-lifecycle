"use client";
/** /floor/t/<token>: what a machine's QR label opens. Hands the token to the floor app (/floor?t=), which resolves
 *  it from the API or from this device's saved scans. The service worker does the same redirect offline. */
import { BarePage } from "@/components/shell/bare-page";
import { useParams, useRouter } from "next/navigation";
import { Suspense, useEffect } from "react";

function Go() {
  const { token } = useParams<{ token: string }>();
  const router = useRouter();
  useEffect(() => { router.replace(`/floor?t=${encodeURIComponent(token)}`); }, [router, token]);
  return <main data-bare-page className="min-h-screen bg-canvas p-6 text-base text-ink"><BarePage />Opening the machine…</main>;
}

export default function ScanPage() {
  return <Suspense fallback={<main data-bare-page className="min-h-screen bg-canvas"><BarePage /></main>}><Go /></Suspense>;
}
