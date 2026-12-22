"use client";
/** /it-review/<token>: the IT reviewer's page (brief 116). Outside the app shell (data-bare-page), no login: the
 *  signed, expiring token is the only credential and names one pilot's review. Needs "/it-review/" in the public
 *  paths of lib/auth/paths.ts (see the PR's integration notes). */
import { BarePage } from "@/components/shell/bare-page";
import { Suspense } from "react";
import { useParams } from "next/navigation";
import { ItReviewPage } from "@/features/plans/it-review-public";

function Inner() {
  const { token } = useParams<{ token: string }>();
  return <ItReviewPage token={token} />;
}

export default function Page() {
  return (
    <Suspense fallback={<main data-bare-page className="mx-auto w-full max-w-5xl px-4 py-6"><BarePage /><div role="status" aria-label="Loading the review" className="h-40 rounded-lg bg-surface-sunken" /></main>}>
      <Inner />
    </Suspense>
  );
}
