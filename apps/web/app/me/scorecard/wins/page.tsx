"use client";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { PageHeader } from "@/components/ui/primitives";
import { MyWinsCard } from "@/features/my-wins/my-wins-card";

/** /me/scorecard/wins: the same card the Me hub shows, on its own page (brief 264). Personal; no person id anywhere. */
export default function Page() {
  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader title="My wins" description="What you closed this week and the downtime you got back. Just for you." />
      <ErrorBoundary><MyWinsCard /></ErrorBoundary>
    </div>
  );
}
