"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { MachinePicker } from "@/features/walkdown/machine-picker";
import { MachineWalkdown } from "@/features/walkdown/machine-walkdown";

/** /walkdown → pick plant, line, machine (?plant=&line=); /walkdown?machine= walks that machine. */
function WalkdownFromQuery() {
  const q = useSearchParams();
  const machine = q.get("machine");
  if (machine) return <MachineWalkdown key={machine} machineId={machine} />;
  return <MachinePicker plantId={q.get("plant") ?? undefined} lineId={q.get("line") ?? undefined} />;
}

export default function Page() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}>
        <WalkdownFromQuery />
      </Suspense>
    </ErrorBoundary>
  );
}
