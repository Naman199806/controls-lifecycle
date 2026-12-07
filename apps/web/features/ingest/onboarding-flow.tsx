"use client";
/** First-run wizard: company, then plant + line, then the first file or nameplate photo. */
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, ButtonLink, Card, Field, Input, cx } from "@/components/ui/primitives";
import { createTenant } from "@/features/tenants/api";
import { useTenant } from "@/features/tenants/tenant-provider";
import { createLine, createPlant } from "@/features/plants/api";
import {
  clearOnboarding, finishHref, INITIAL_ONBOARDING, loadOnboarding, saveOnboarding, STEP_LABELS,
  type OnboardingState, type OnboardingStep,
} from "./onboarding-state";
import { UploadView } from "./upload-view";
import { CameraIcon, Stepper, UploadIcon } from "./ui";

function session(): Storage | null {
  try { return typeof window !== "undefined" ? window.sessionStorage : null; } catch { return null; }
}

export function OnboardingFlow() {
  const router = useRouter();
  const { tenants, active, refresh, select } = useTenant();
  const [state, setState] = useState<OnboardingState>(INITIAL_ONBOARDING);
  const [hydrated, setHydrated] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [mode, setMode] = useState<"file" | "photo">("file");
  // Latest state for async handlers; saved synchronously because switching tenant remounts this page.
  const latest = useRef(state);

  useEffect(() => {
    // sessionStorage is only readable on the client, so restore progress after mount.
    const restored = loadOnboarding(session());
    latest.current = restored;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setState(restored);
    setHydrated(true);
  }, []);

  function update(patch: Partial<OnboardingState>) {
    const next = { ...latest.current, ...patch };
    latest.current = next;
    saveOnboarding(session(), next);
    setState(next);
    setError(null);
  }
  const go = (step: OnboardingStep) => update({ step });

  function finish(href = finishHref(state)) {
    clearOnboarding(session());
    router.push(href);
  }

  async function run(fn: () => Promise<void>) {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  const submitCompany = (e: React.FormEvent) => {
    e.preventDefault();
    const name = state.companyName.trim();
    if (!name) return;
    run(async () => {
      // Already created before a refresh: don't make a second company.
      if (state.tenantId) { go(2); return; }
      const t = await createTenant(name);
      update({ tenantId: t.id, step: 2 });
      await refresh();
      select(t.id);
    });
  };

  const submitPlant = (e: React.FormEvent) => {
    e.preventDefault();
    const plantName = state.plantName.trim();
    const lineName = state.lineName.trim();
    if (!plantName || !lineName) return;
    run(async () => {
      const plantId = state.plantId ?? (await createPlant({ name: plantName })).id;
      update({ plantId });
      const lineId = state.lineId ?? (await createLine(plantId, { name: lineName })).id;
      update({ plantId, lineId, step: 3 });
    });
  };

  const hasCompany = (tenants?.length ?? 0) > 0;
  const step = state.step;

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <header>
        <p className="text-xs font-medium text-ink-muted">Welcome to Racklore · about 3 minutes</p>
        <h1 className="mt-1 text-xl font-semibold tracking-tight text-ink">Set up your workspace</h1>
        <p className="mt-1 text-sm text-ink-muted">Three short steps to your first risk list. You can skip any step and come back later.</p>
      </header>

      <Stepper steps={[STEP_LABELS[1], STEP_LABELS[2], STEP_LABELS[3]]} current={step} />

      <div className={cx(!hydrated && "opacity-0")} aria-busy={!hydrated}>
        {step === 1 && (
          <Card>
            <form onSubmit={submitCompany} className="space-y-4 px-4 py-4 sm:px-6 sm:py-5">
              <div>
                <h2 className="text-base font-semibold text-ink">What is your company called?</h2>
                <p className="mt-1 text-sm text-ink-muted">Plants, machines and storerooms live inside a company workspace. You will be its owner and can invite your team later.</p>
              </div>
              <Field label="Company name" hint={state.tenantId ? "Already created." : undefined}>
                <Input autoFocus required maxLength={200} className="h-11" value={state.companyName} readOnly={!!state.tenantId}
                  onChange={(e) => update({ companyName: e.target.value })} placeholder="Acme Plastics" />
              </Field>
              {error != null && <ErrorNotice error={error} />}
              <StepActions
                primary={<Button type="submit" variant="primary" className="h-11 w-full sm:w-auto" disabled={busy || !state.companyName.trim()}>{busy ? "Creating…" : state.tenantId ? "Continue" : "Create company"}</Button>}
                skip={hasCompany ? <Button variant="ghost" className="h-11" onClick={() => go(2)}>Skip, use {active?.name ?? "current company"}</Button> : null}
              />
            </form>
          </Card>
        )}

        {step === 2 && (
          <Card>
            <form onSubmit={submitPlant} className="space-y-4 px-4 py-4 sm:px-6 sm:py-5">
              <div>
                <h2 className="text-base font-semibold text-ink">Name your first plant and line</h2>
                <p className="mt-1 text-sm text-ink-muted">Names only. Site codes, storerooms and more lines can be added later from Plants.</p>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Plant">
                  <Input autoFocus required maxLength={200} className="h-11" value={state.plantName}
                    onChange={(e) => update({ plantName: e.target.value, plantId: null, lineId: null })} placeholder="Akron Assembly" />
                </Field>
                <Field label="Line">
                  <Input required maxLength={200} className="h-11" value={state.lineName}
                    onChange={(e) => update({ lineName: e.target.value, lineId: null })} placeholder="Filler line 1" />
                </Field>
              </div>
              {error != null && <ErrorNotice error={error} />}
              <StepActions
                back={<Button variant="ghost" className="h-11" onClick={() => go(1)}>Back</Button>}
                primary={<Button type="submit" variant="primary" className="h-11 w-full sm:w-auto" disabled={busy || !state.plantName.trim() || !state.lineName.trim()}>{busy ? "Saving…" : "Continue"}</Button>}
                skip={<Button variant="ghost" className="h-11" onClick={() => go(3)}>Skip this step</Button>}
              />
            </form>
          </Card>
        )}

        {step === 3 && (
          <div className="space-y-4">
            <Card className="px-4 py-4 sm:px-6 sm:py-5">
              <h2 className="text-base font-semibold text-ink">Add your first data</h2>
              <p className="mt-1 text-sm text-ink-muted">Upload a PLC project file for a whole rack at once, or photograph one nameplate on the floor.</p>
              <div role="radiogroup" aria-label="How to add data" className="mt-4 grid gap-2 sm:grid-cols-2">
                <ModeCard selected={mode === "file"} onSelect={() => setMode("file")} icon={<UploadIcon className="size-5" />}
                  title="Upload a PLC project file" body="L5X, AML or GX Works CSV. Best on a laptop." />
                <ModeCard selected={mode === "photo"} onSelect={() => setMode("photo")} icon={<CameraIcon className="size-5" />}
                  title="Take a nameplate photo" body="AI reads the label, you check it. Best on a phone." />
              </div>
            </Card>

            {mode === "file" ? (
              <UploadView
                embedded
                initialTarget={{ plantId: state.plantId ?? "", lineId: state.lineId ?? "", machineId: state.lineId ? "__new" : "" }}
                onImported={(o) => update({ machineId: o.machine?.id ?? null })}
                doneAction={(o) => (
                  <Button variant="primary" className="h-10" onClick={() => finish(finishHref({ machineId: o.machine?.id ?? null }))}>
                    {o.machine ? "Finish and open machine" : "Finish"}
                  </Button>
                )}
              />
            ) : (
              <Card className="space-y-3 px-4 py-4 sm:px-6">
                <p className="text-sm text-ink-muted">Capture opens the camera on your phone. Fields the AI reads are marked for review before anything is saved.</p>
                <ButtonLink
                  href={state.plantId && state.lineId ? `/capture?plant=${encodeURIComponent(state.plantId)}&line=${encodeURIComponent(state.lineId)}` : "/capture"}
                  variant="primary" className="h-11 w-full sm:w-auto"
                  onClick={() => clearOnboarding(session())}
                >
                  Open nameplate capture
                </ButtonLink>
              </Card>
            )}

            <StepActions
              back={<Button variant="ghost" className="h-11" onClick={() => go(2)}>Back</Button>}
              skip={<Button variant="ghost" className="h-11" onClick={() => finish()}>{state.machineId ? "Finish" : "Skip for now"}</Button>}
            />
          </div>
        )}
      </div>
    </div>
  );
}

function StepActions({ back, primary, skip }: { back?: React.ReactNode; primary?: React.ReactNode; skip?: React.ReactNode }) {
  return (
    <div className="flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:items-center">
      {back}
      <div className="flex flex-col-reverse gap-2 sm:ml-auto sm:flex-row sm:items-center">
        {skip}
        {primary}
      </div>
    </div>
  );
}

function ModeCard({ selected, onSelect, icon, title, body }:
  { selected: boolean; onSelect: () => void; icon: React.ReactNode; title: string; body: string }) {
  return (
    <button
      type="button" role="radio" aria-checked={selected} onClick={onSelect}
      className={cx(
        "flex min-h-16 items-start gap-3 rounded-lg border px-3 py-3 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
        selected ? "border-accent bg-accent-soft" : "border-line-strong bg-surface hover:bg-surface-sunken",
      )}
    >
      <span className={cx("mt-0.5 shrink-0", selected ? "text-accent-strong" : "text-ink-muted")}>{icon}</span>
      <span>
        <span className="block text-sm font-semibold text-ink">{title}</span>
        <span className="mt-0.5 block text-xs text-ink-muted">{body}</span>
      </span>
    </button>
  );
}
