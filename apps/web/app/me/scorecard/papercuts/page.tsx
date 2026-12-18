"use client";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { PageHeader } from "@/components/ui/primitives";
import { PapercutHost } from "@/features/papercuts/papercut-host";
import { PapercutsView } from "@/features/papercuts/papercuts-view";

/** /me/scorecard/papercuts: flag friction in one line, see replies; admins get the list (brief 264). The host steps aside once the shell mounts its own. */
export default function Page() {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Papercuts" description="Small things that get in the way, flagged in one line. Replies come back to your inbox." />
      <ErrorBoundary><PapercutsView /></ErrorBoundary>
      <PapercutHost />
    </div>
  );
}
