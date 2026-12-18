"use client";
/**
 * Settings › Notifications › How I hear about it (brief 204): per channel, everything / only what is assigned to me and
 * escalations / digest only / off, and my own mobile number for text messages. The in-app inbox is always on. Quiet
 * hours are set below, with the other preferences.
 */
import { useEffect, useState } from "react";
import { Form, FormField, SaveBar, SavedNotice, UnsavedGuard, useFieldErrors } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, CardHeader, Input, Select } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { getMyModes, saveMyModes } from "./api";
import { MODE_ORDER, modeErrors, sameJson } from "./settings-errors";
import { CHANNEL_LABEL, MODE_CHANNELS, MODE_LABEL, MODES, type Mode, type Modes } from "./logic";

export function MyModesPanel() {
  const [modes, setModes] = useState<Modes | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const [base, setBase] = useState<Modes | null>(null);
  const errors = modes ? modeErrors(modes) : {};
  const fe = useFieldErrors("my-modes", errors, MODE_ORDER);

  useEffect(() => {
    let live = true;
    getMyModes().then((m) => { if (live) { setModes(m); setBase(m); } }, (e) => { if (live) setError(e); });
    return () => { live = false; };
  }, []);

  if (error != null && !modes) return <ErrorNotice error={error} />;
  if (!modes) return <SkeletonRows rows={3} label="Loading how you hear about things" />;
  const dirty = base != null && !sameJson(base.modes, modes.modes) || (base?.phone ?? "") !== (modes.phone ?? "");
  const setMode = (ch: string, mode: Mode) => { setModes({ ...modes, modes: { ...modes.modes, [ch]: mode } }); setSaved(false); };
  const save = async () => {
    setError(null);
    try { const next = await saveMyModes(modes.modes as Record<string, Mode>, modes.phone ?? ""); setModes(next); setBase(next); fe.reset(); setSaved(true); } catch (e) { setError(e); }
  };
  return (
    <Card>
      <CardHeader title="How I hear about it" subtitle="When a ticket is assigned to you, escalated or changed. Pick what each channel may send you." />
      <div className="space-y-3 p-4" data-testid="my-modes">
        <UnsavedGuard dirty={dirty} />
        {error != null && <ErrorNotice error={error} />}
        <Form label="How I hear about it" onSubmit={fe.handleSubmit(save)} summary={fe.summary} summaryRef={fe.summaryRef}>
          <div className="grid gap-3 md:grid-cols-2">
            {MODE_CHANNELS.map((ch) => (
              <FormField key={ch} id={fe.id(ch)} label={CHANNEL_LABEL[ch]} required hint={ch === "in_app" ? "Always on." : undefined} error={fe.errorFor(ch)}>
                <Select aria-label={`${CHANNEL_LABEL[ch]} mode`} value={modes.modes[ch] ?? "off"} onChange={(e) => setMode(ch, e.target.value as Mode)} disabled={ch === "in_app"}>
                  {MODES.filter((m) => ch !== "in_app" || m !== "off").map((m) => <option key={m} value={m}>{MODE_LABEL[m]}</option>)}
                </Select>
              </FormField>
            ))}
            <FormField id={fe.id("phone")} label="My mobile number" hint="Only used for text messages to you. Start with + and the country code." error={fe.errorFor("phone")}>
              <Input type="tel" inputMode="tel" value={modes.phone ?? ""} placeholder="+15551234567" onBlur={() => fe.touch("phone")}
                onChange={(e) => { setModes({ ...modes, phone: e.target.value }); setSaved(false); }} />
            </FormField>
          </div>
          <SavedNotice show={saved && !dirty} what="How you hear about it" />
          <SaveBar dirty={dirty} label="Save how I hear about it" />
        </Form>
      </div>
    </Card>
  );
}
