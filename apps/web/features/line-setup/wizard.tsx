"use client";
/**
 * Add a line, step by step (brief 196): five short steps, saved as you go. /lines/[id]/setup?step=n reopens any step,
 * so a person can leave and resume, and edit later. Read-only toward plant systems: nothing here writes to a PLC,
 * MES or CMMS.
 */
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageHeader } from "@/components/ui/primitives";
import { getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { getSetup } from "./api";
import { BasicsStep } from "./step-basics";
import { CheckStep } from "./step-check";
import { MachinesStep } from "./step-machines";
import { PeopleStep } from "./step-people";
import { StationsStep } from "./step-stations";
import { stepFromParam, STEPS } from "./logic";
import type { Setup } from "./types";

function WizardInner() {
  const { id: lineId } = useParams<{ id: string }>();
  const router = useRouter();
  const params = useSearchParams();
  const [setup, setSetup] = useState<Setup | null>(null);
  const [plant, setPlant] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    let live = true;
    getSetup(lineId).then(async (s) => { if (!live) return; setSetup(s); setPlant((await getPlant(s.plant_id).catch(() => null))?.name ?? null); }, (e) => { if (live) setError(e); });
    return () => { live = false; };
  }, [lineId]);

  const asked = params.get("step");
  const step = setup ? stepFromParam(asked, setup.finished_at ? 5 : Math.max(1, setup.step)) : 1;
  const goto = useCallback((n: number) => { router.push(`/lines/${encodeURIComponent(lineId)}/setup?step=${n}`); if (typeof window !== "undefined") window.scrollTo({ top: 0 }); }, [router, lineId]);

  if (error != null) return <ErrorNotice error={error} />;
  if (!setup) return <SkeletonRows rows={6} label="Loading setup" />;
  const done = new Set(setup.checklist.filter((c) => c.done).map((c) => c.step));
  const missingBy = (k: string) => setup.checklist.some((c) => c.step === k && !c.done);
  const common = { setup, onSaved: setSetup, goto };
  return (
    <div className="mx-auto max-w-4xl">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: plant ?? "Plant", href: `/plants/${encodeURIComponent(setup.plant_id)}` }, { label: setup.line_name, href: `/lines/${encodeURIComponent(lineId)}` }, { label: "Setup" }]} />
      <PageHeader title={`Set up ${setup.line_name}`} eyebrow={setup.sample ? "Sample line" : undefined}
        description={setup.finished_at ? "Setup is finished. Reopen any step to change it; history, stops and work orders stay attached." : "Five short steps. Every change is saved, so you can leave and pick up where you stopped."} />
      <nav aria-label="Setup steps" className="mb-5">
        <p className="text-sm font-medium text-ink sm:hidden" aria-live="polite">Step {step} of {STEPS.length}: {STEPS[step - 1].label}</p>
        <ol className="mt-2 flex gap-1 overflow-x-auto sm:mt-0">
          {STEPS.map((s, i) => {
            const n = i + 1;
            const current = n === step;
            const okay = s.key === "check" ? !!setup.finished_at : !missingBy(s.key) && done.has(s.key) || (s.key === "people" && !missingBy("people"));
            return (
              <li key={s.key} className="min-w-0 flex-1">
                <button type="button" onClick={() => goto(n)} aria-current={current ? "step" : undefined} title={s.hint}
                  className={`flex min-h-11 w-full items-center justify-center gap-1.5 rounded-md border px-2 text-sm font-medium md:min-h-10 ${current ? "border-accent-strong bg-accent-soft text-ink" : "border-line bg-surface text-ink-muted hover:bg-surface-sunken"}`}>
                  <span aria-hidden className={`inline-flex size-5 items-center justify-center rounded-full text-xs ${okay ? "bg-success text-white" : "bg-surface-sunken text-ink"}`}>{okay ? "✓" : n}</span>
                  <span className="hidden truncate sm:inline">{s.label}</span>
                  <span className="sr-only sm:hidden">{s.label}{okay ? ", done" : ""}</span>
                </button>
              </li>
            );
          })}
        </ol>
      </nav>
      <section aria-label={STEPS[step - 1].label} className="rounded-lg border border-line bg-surface p-4 md:p-6">
        <h2 className="mb-1 text-base font-semibold text-ink">{step}. {STEPS[step - 1].label}</h2>
        <p className="mb-4 text-sm text-ink-muted">{STEPS[step - 1].hint}</p>
        {/* key: reopening a step starts from what was saved */}
        {step === 1 && <BasicsStep key={`b-${setup.line_name}`} {...common} />}
        {step === 2 && <StationsStep {...common} />}
        {step === 3 && <MachinesStep {...common} />}
        {step === 4 && <PeopleStep {...common} />}
        {step === 5 && <CheckStep {...common} />}
      </section>
    </div>
  );
}

export function SetupWizard() {
  return <Suspense fallback={<SkeletonRows rows={6} label="Loading setup" />}><WizardInner /></Suspense>;
}
