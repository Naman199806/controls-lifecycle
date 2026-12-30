"use client";
/** Accept page (brief 190): who invited you, your role and lines, one button. Then that role's Home. */
import { useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, Field, Input } from "@/components/ui/primitives";
import { supabaseBrowser } from "@/lib/auth/browser-client";
import { AUTH_ENABLED } from "@/lib/auth/config";
import { JOB_HINT, JOB_LABEL } from "@/features/personas/jobs";
import { loadAllLines } from "@/features/personas/all-lines";
import { PERSONA_HINT, PERSONA_LABEL } from "@/features/personas/logic";
import { useTenant } from "@/features/tenants/tenant-provider";
import { acceptWithPreset } from "./invite-api";
import { firstLanding, parseInvitePreset } from "./invite-logic";

export function InviteAccept() {
  const { token } = useParams<{ token: string }>();
  const sp = useSearchParams();
  const preset = parseInvitePreset((k) => sp.get(k));
  const [lineNames, setLineNames] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const { tenants, refresh, select } = useTenant();
  // Brief 384: the lines are the company's: somebody not yet in one may not read them.
  const member = !AUTH_ENABLED || !!tenants?.length;
  const key = preset.lineIds.join(",");
  const [name, setName] = useState("");
  const typed = useRef(false);

  useEffect(() => {
    if (!AUTH_ENABLED) return;
    let live = true;
    supabaseBrowser().then((sb) => sb?.auth.getSession()).then((s) => {
      const full = s?.data.session?.user.user_metadata?.full_name;
      if (live && !typed.current && typeof full === "string") setName(full);
    }, () => {});
    return () => { live = false; };
  }, []);

  useEffect(() => {
    if (!key || !member) return;
    let live = true;
    loadAllLines().then((all) => { if (live) setLineNames(key.split(",").map((id) => all.find((l) => l.id === id)?.name ?? "")); }, () => {});
    return () => { live = false; };
  }, [key, member]);

  async function accept() {
    setBusy(true); setError(null);
    try {
      const t = await acceptWithPreset(token, preset, name);
      await refresh();
      select(t.id);
      // A full load so Home, the sidebar and the role control all start from the role just chosen.
      // An invite from the org chart (brief 228) lands on the welcome flow.
      window.location.assign(sp.get("w") === "1" ? "/welcome" : firstLanding(preset.persona, preset.lineIds, preset.job));
    } catch (e) { setError(e); setBusy(false); }
  }

  const named = (lineNames ?? []).filter(Boolean);
  return (
    <div className="flex min-h-[70vh] items-center justify-center py-8">
      <Card className="w-full max-w-md px-6 py-6">
        <div className="mb-5 flex items-center gap-2">
          <span aria-hidden className="grid size-8 place-items-center rounded-md bg-accent font-semibold text-accent-ink">R</span>
          <span className="text-sm font-semibold tracking-tight text-ink">Racklore</span>
        </div>
        <h1 className="text-xl font-semibold tracking-tight text-ink">
          {preset.by ? `${preset.by} invited you` : "You are invited"}{preset.company ? ` to ${preset.company}` : ""}
        </h1>
        {sp.get("why") && <p data-invite-why className="mt-2 text-sm text-ink">{sp.get("why")!.slice(0, 300)}.</p>}
        <dl className="mt-4 space-y-2 text-sm">
          <div className="flex justify-between gap-4"><dt className="text-ink-muted">Invited by</dt><dd data-invite-by className="font-medium text-ink">{preset.by || "A colleague"}</dd></div>
          <div className="flex justify-between gap-4"><dt className="text-ink-muted">Your role</dt><dd data-invite-role className="font-medium text-ink">{preset.job ? JOB_LABEL[preset.job] : PERSONA_LABEL[preset.persona]}</dd></div>
          <div className="flex justify-between gap-4"><dt className="text-ink-muted">Your {preset.lineIds.length === 1 ? "line" : "lines"}</dt>
            <dd data-invite-lines className="text-right font-medium text-ink">{preset.lineIds.length === 0 ? "None yet" : named.length ? named.join(", ") : `${preset.lineIds.length} selected`}</dd></div>
        </dl>
        <p className="mt-3 text-sm text-ink-muted">{preset.job ? JOB_HINT[preset.job] : `${PERSONA_HINT[preset.persona]} You can change what you see later from the sidebar; an owner or admin gives you your job.`}</p>
        <div className="mt-5 space-y-3">
          <Field label="Your name" hint="What your colleagues will see.">
            <Input value={name} maxLength={120} autoComplete="name" className="h-11" onChange={(e) => { typed.current = true; setName(e.target.value); }} />
          </Field>
          <Button variant="primary" onClick={accept} disabled={busy} className="h-10 w-full">{busy ? "Joining…" : "Accept and join"}</Button>
          {error != null && <ErrorNotice error={error} />}
          <p className="text-center text-xs text-ink-faint">Not expecting this? Close the page; nothing changes until you accept.</p>
        </div>
      </Card>
    </div>
  );
}
