"use client";
/** First-run wizard: company, plant + line, first data (asset list, PLC project or OEM manual), first report. AI is asked about straight after the company. */
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Button, Card, Field, Input, cx } from "@/components/ui/primitives";
import { startSampleCompany } from "@/features/ai-switch/api";
import { createTenant } from "@/features/tenants/api";
import { useTenant } from "@/features/tenants/tenant-provider";
import { createLine, createPlant } from "@/features/plants/api";
import {
  clearOnboarding, finishHref, INITIAL_ONBOARDING, loadOnboarding, saveOnboarding,
  type OnboardingState, type OnboardingStep,
} from "@/features/ingest/onboarding-state";
import { Stepper } from "@/features/ingest/ui";
import { LanguageSwitch } from "@/features/signin/language-switch";
import { PlainError } from "@/features/signin/plain-error";
import { useSetupT } from "@/lib/i18n/setup";
import { AiStep } from "./ai-step";
import { DataSourceStep } from "./data-source-step";
import { FirstReportStep } from "./first-report-step";

function session(): Storage | null {
  try { return typeof window !== "undefined" ? window.sessionStorage : null; } catch { return null; }
}

export function OnboardingFlow() {
  const { t } = useSetupT();
  const router = useRouter();
  const { tenants, active, refresh, select } = useTenant();
  const [state, setState] = useState<OnboardingState>(INITIAL_ONBOARDING);
  const [hydrated, setHydrated] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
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
  const go = (step: OnboardingStep) => {
    update({ step });
    // A new step starts at its heading, not wherever the last step was scrolled to.
    if (typeof window !== "undefined") window.scrollTo({ top: 0 });
  };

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
      const company = await createTenant(name);
      startSampleCompany();
      update({ tenantId: company.id, step: 2 });
      await refresh();
      select(company.id);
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
      update({ plantId, lineId, step: 4 });
    });
  };

  const hasCompany = (tenants?.length ?? 0) > 0;
  const step = state.step;

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <header>
        <LanguageSwitch className="mb-2" />
        <p className="text-xs font-medium text-ink-muted">{t("setup.welcome")}</p>
        <h1 className="mt-1 text-xl font-semibold tracking-tight text-ink">{t("setup.title")}</h1>
        <p className="mt-1 text-sm text-ink-muted">{t("setup.intro")}</p>
      </header>

      <Stepper steps={[1, 2, 3, 4, 5].map((n) => t(`setup.label_${n}`))} current={step}
        text={{ nav: t("setup.progress"), position: t("setup.step_of", { n: step, total: 5 }), done: t("setup.done"), here: t("setup.current") }} />

      <div className={cx(!hydrated && "opacity-0")} aria-busy={!hydrated}>
        {step === 1 && (
          <Card>
            <form onSubmit={submitCompany} className="space-y-4 px-4 py-4 sm:px-6 sm:py-5">
              <div>
                <h2 className="text-base font-semibold text-ink">{t("setup.company_q")}</h2>
                <p className="mt-1 text-sm text-ink-muted">{t("setup.company_body")}</p>
              </div>
              <Field label={t("setup.company_name")} hint={state.tenantId ? t("setup.company_created") : undefined}>
                <Input autoFocus required maxLength={200} className="h-11" value={state.companyName} readOnly={!!state.tenantId}
                  onChange={(e) => update({ companyName: e.target.value })} placeholder="Acme Plastics" />
              </Field>
              {error != null && <PlainError error={error} />}
              <StepActions
                primary={<Button type="submit" variant="primary" className="h-11 w-full sm:w-auto" disabled={busy || !state.companyName.trim()}>{busy ? t("setup.creating") : state.tenantId ? t("setup.continue") : t("setup.company_create")}</Button>}
                skip={hasCompany ? <Button variant="ghost" className="h-11" onClick={() => go(2)}>{t("setup.company_skip", { name: active?.name ?? t("setup.company_current") })}</Button> : null}
              />
            </form>
          </Card>
        )}

        {step === 2 && <AiStep onBack={() => go(1)} onDone={() => go(3)} />}

        {step === 3 && (
          <Card>
            <form onSubmit={submitPlant} className="space-y-4 px-4 py-4 sm:px-6 sm:py-5">
              <div>
                <h2 className="text-base font-semibold text-ink">{t("setup.plant_title")}</h2>
                <p className="mt-1 text-sm text-ink-muted">{t("setup.plant_body")}</p>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label={t("setup.plant")}>
                  <Input autoFocus required maxLength={200} className="h-11" value={state.plantName}
                    onChange={(e) => update({ plantName: e.target.value, plantId: null, lineId: null })} placeholder="Akron Assembly" />
                </Field>
                <Field label={t("setup.line")}>
                  <Input required maxLength={200} className="h-11" value={state.lineName}
                    onChange={(e) => update({ lineName: e.target.value, lineId: null })} placeholder="Filler line 1" />
                </Field>
              </div>
              {error != null && <PlainError error={error} />}
              <StepActions
                back={<Button variant="ghost" className="h-11" onClick={() => go(2)}>{t("setup.back")}</Button>}
                primary={<Button type="submit" variant="primary" className="h-11 w-full sm:w-auto" disabled={busy || !state.plantName.trim() || !state.lineName.trim()}>{busy ? t("setup.saving") : t("setup.continue")}</Button>}
                skip={<Button variant="ghost" className="h-11" onClick={() => go(4)}>{t("setup.skip_step")}</Button>}
              />
            </form>
          </Card>
        )}

        {step === 4 && (
          <div className="space-y-4">
            <DataSourceStep
              plantId={state.plantId} lineId={state.lineId} source={state.firstSource}
              onSource={(firstSource) => update({ firstSource })}
              onImported={(machineId) => update({ machineId })}
              onReport={() => go(5)}
            />
            <StepActions
              back={<Button variant="ghost" className="h-11" onClick={() => go(3)}>{t("setup.back")}</Button>}
              skip={<Button variant="ghost" className="h-11" onClick={() => finish()}>{t("setup.skip_now")}</Button>}
              primary={<Button className="h-11 w-full sm:w-auto" onClick={() => go(5)}>{t("setup.see_report")}</Button>}
            />
          </div>
        )}

        {step === 5 && (
          <div className="space-y-4">
            <FirstReportStep plantId={state.plantId} onAddData={() => go(4)} onFinish={(href) => finish(href)} />
            <StepActions
              back={<Button variant="ghost" className="h-11" onClick={() => go(4)}>{t("setup.back")}</Button>}
              primary={<Button className="h-11 w-full sm:w-auto" onClick={() => finish()}>{t("setup.finish")}</Button>}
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

