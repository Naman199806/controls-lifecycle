"use client";
/**
 * Settings › Notifications › How I hear about it (brief 204): per channel, everything / only what is assigned to me and
 * escalations / digest only / off, and my own mobile number for text messages. The in-app inbox is always on. Quiet
 * hours are set below, with the other preferences.
 */
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { getMyModes, saveMyModes } from "./api";
import { CHANNEL_LABEL, checkModes, MODE_CHANNELS, MODE_LABEL, MODES, type Mode, type Modes } from "./logic";

export function MyModesPanel() {
  const [modes, setModes] = useState<Modes | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    let live = true;
    getMyModes().then((m) => { if (live) setModes(m); }, (e) => { if (live) setError(e); });
    return () => { live = false; };
  }, []);

  if (error != null && !modes) return <ErrorNotice error={error} />;
  if (!modes) return <SkeletonRows rows={3} label="Loading how you hear about things" />;
  const problem = checkModes(modes);
  const setMode = (ch: string, mode: Mode) => { setModes({ ...modes, modes: { ...modes.modes, [ch]: mode } }); setMsg(""); };
  const save = async () => {
    setError(null);
    try { setModes(await saveMyModes(modes.modes as Record<string, Mode>, modes.phone ?? "")); setMsg("Saved."); } catch (e) { setError(e); }
  };
  return (
    <Card>
      <CardHeader title="How I hear about it" subtitle="When a ticket is assigned to you, escalated or changed. Pick what each channel may send you." />
      <div className="space-y-3 p-4" data-testid="my-modes">
        {error != null && <ErrorNotice error={error} />}
        <div className="grid gap-3 md:grid-cols-2">
          {MODE_CHANNELS.map((ch) => (
            <Field key={ch} label={CHANNEL_LABEL[ch]} hint={ch === "in_app" ? "Always on." : undefined}>
              <Select aria-label={`${CHANNEL_LABEL[ch]} mode`} value={modes.modes[ch] ?? "off"} onChange={(e) => setMode(ch, e.target.value as Mode)} disabled={ch === "in_app"}>
                {MODES.filter((m) => ch !== "in_app" || m !== "off").map((m) => <option key={m} value={m}>{MODE_LABEL[m]}</option>)}
              </Select>
            </Field>
          ))}
          <Field label="My mobile number" hint="Only used for text messages to you. Start with + and the country code.">
            <Input type="tel" inputMode="tel" value={modes.phone ?? ""} placeholder="+15551234567"
              onChange={(e) => { setModes({ ...modes, phone: e.target.value }); setMsg(""); }} />
          </Field>
        </div>
        {problem && <p className="text-xs text-danger">{problem}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" size="md" onClick={() => void save()} disabled={!!problem}>Save how I hear about it</Button>
          <span role="status" className="text-sm text-ink-muted">{msg}</span>
        </div>
      </div>
    </Card>
  );
}
