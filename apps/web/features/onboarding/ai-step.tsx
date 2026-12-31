"use client";
/** Guided setup, step 2 (brief 323): AI starts off. Say what it does and what is sent to whom, then ask. */
import { useState } from "react";
import { Button, Card } from "@/components/ui/primitives";
import { getAiSetting, putAiSetting } from "@/features/ai-switch/api";
import { useLoad } from "@/features/plants/use-load";
import { PlainError } from "@/features/signin/plain-error";
import { useSetupT } from "@/lib/i18n/setup";

/** What it does, what is sent, to whom, and what happens with it off. */
const FACTS = ["does", "sent", "who", "offline"];

export function AiStep({ onDone, onBack }: { onDone: () => void; onBack: () => void }) {
  const { t } = useSetupT();
  const { data, error } = useLoad(getAiSetting, []);
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const on = data?.ai_off === false;

  async function turnOn() {
    setBusy(true); setSaveError(null);
    try { await putAiSetting(false); onDone(); }
    catch (e) { setSaveError(e); }
    finally { setBusy(false); }
  }

  return (
    <Card aria-label={t("setup.ai_aria")}>
      <div className="space-y-4 px-4 py-4 sm:px-6 sm:py-5">
        <div>
          <h2 className="text-base font-semibold text-ink">{t(on ? "setup.ai_on_title" : "setup.ai_ask")}</h2>
          <p className="mt-1 text-sm text-ink-muted">{t(on ? "setup.ai_on_body" : "setup.ai_off_body")}</p>
        </div>
        <dl className="space-y-3 text-sm">
          {FACTS.map((f) => (
            <div key={f}>
              <dt className="font-semibold text-ink">{t(`setup.ai_${f}_t`)}</dt>
              <dd className="mt-0.5 text-ink-muted">{t(`setup.ai_${f}`)}</dd>
            </div>
          ))}
        </dl>
        {error != null && <PlainError error={error} />}
        {saveError != null && <PlainError error={saveError} />}
        <div className="flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:items-center">
          <Button variant="ghost" className="h-11" onClick={onBack}>{t("setup.back")}</Button>
          <div className="flex flex-col-reverse gap-2 sm:ml-auto sm:flex-row sm:items-center">
            {on ? <Button variant="primary" className="h-11 w-full sm:w-auto" onClick={onDone}>{t("setup.continue")}</Button> : (
              <>
                <Button className="h-11 w-full sm:w-auto" onClick={onDone} disabled={busy}>{t("setup.ai_not_now")}</Button>
                <Button variant="primary" className="h-11 w-full sm:w-auto" onClick={turnOn} disabled={busy || !data}>{t(busy ? "setup.ai_turning_on" : "setup.ai_turn_on")}</Button>
              </>
            )}
          </div>
        </div>
      </div>
    </Card>
  );
}
