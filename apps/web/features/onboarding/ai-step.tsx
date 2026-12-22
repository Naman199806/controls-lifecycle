"use client";
/** Guided setup, step 2 (brief 323): AI starts off. Say what it does and what is sent to whom, then ask. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card } from "@/components/ui/primitives";
import { getAiSetting, putAiSetting } from "@/features/ai-switch/api";
import { useLoad } from "@/features/plants/use-load";

const FACTS: { title: string; body: string }[] = [
  { title: "What it does", body: "Reads nameplate photos, sorts the rows and columns the fixed rules could not, reads manual lines outside parts tables, answers questions and drafts summaries. It suggests; a person confirms. It never says a part is compatible or safe to install." },
  { title: "What is sent", body: "Only what the feature you use needs: those rows or manual lines, the photo (its location data is removed first), or your question with the records looked up to answer it. Text goes as written, including names and device addresses. Never whole export files, keys or passwords." },
  { title: "Who it is sent to", body: "An AI provider: OpenAI or Anthropic, whichever this installation is set up with. Their API terms on storage and training apply." },
  { title: "With AI off", body: "Nothing is sent to a provider. Imports, part matching, risk scores and compatibility checks run on fixed rules, and you can type or map the rest yourself." },
];

export function AiStep({ onDone, onBack }: { onDone: () => void; onBack: () => void }) {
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
    <Card aria-label="AI features">
      <div className="space-y-4 px-4 py-4 sm:px-6 sm:py-5">
        <div>
          <h2 className="text-base font-semibold text-ink">{on ? "AI is on for this company" : "Do you want AI turned on?"}</h2>
          <p className="mt-1 text-sm text-ink-muted">{on ? "An owner or admin can turn it off in Settings > Security at any time." : "It is off now. An owner or admin can change this later in Settings > Security, and each change is in the audit trail."}</p>
        </div>
        <dl className="space-y-3 text-sm">
          {FACTS.map((f) => (
            <div key={f.title}>
              <dt className="font-semibold text-ink">{f.title}</dt>
              <dd className="mt-0.5 text-ink-muted">{f.body}</dd>
            </div>
          ))}
        </dl>
        {error != null && <ErrorNotice error={error} />}
        {saveError != null && <ErrorNotice error={saveError} />}
        <div className="flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:items-center">
          <Button variant="ghost" className="h-11" onClick={onBack}>Back</Button>
          <div className="flex flex-col-reverse gap-2 sm:ml-auto sm:flex-row sm:items-center">
            {on ? <Button variant="primary" className="h-11 w-full sm:w-auto" onClick={onDone}>Continue</Button> : (
              <>
                <Button className="h-11 w-full sm:w-auto" onClick={onDone} disabled={busy}>Not now</Button>
                <Button variant="primary" className="h-11 w-full sm:w-auto" onClick={turnOn} disabled={busy || !data}>{busy ? "Turning on…" : "Turn AI on"}</Button>
              </>
            )}
          </div>
        </div>
      </div>
    </Card>
  );
}
