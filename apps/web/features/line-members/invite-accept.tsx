"use client";
/** Accept page (brief 190, 385): who invited you, to which plant and what happens next; only then your name and one
 *  button. Then that role's Home. English or Spanish, from the invite's link alone until the person has joined. */
import { useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { Button, ButtonLink, Card, Field, Input } from "@/components/ui/primitives";
import { supabaseBrowser } from "@/lib/auth/browser-client";
import { AUTH_ENABLED } from "@/lib/auth/config";
import { useSigninT } from "@/lib/i18n/signin";
import { loadAllLines } from "@/features/personas/all-lines";
import { useTenant } from "@/features/tenants/tenant-provider";
import { LanguageSwitch } from "@/features/signin/language-switch";
import { inviteIsDead } from "@/features/signin/logic";
import { PlainError } from "@/features/signin/plain-error";
import { acceptWithPreset } from "./invite-api";
import { firstLanding, parseInvitePreset } from "./invite-logic";

function Row({ label, data, children }: { label: string; data: Record<string, boolean>; children: React.ReactNode }) {
  return <div className="flex justify-between gap-4"><dt className="text-ink-muted">{label}</dt><dd {...data} className="text-right font-medium text-ink">{children}</dd></div>;
}

export function InviteAccept() {
  const { t } = useSigninT();
  const { token } = useParams<{ token: string }>();
  const sp = useSearchParams();
  const preset = parseInvitePreset((k) => sp.get(k), (k) => sp.getAll(k));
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
      const joined = await acceptWithPreset(token, preset, name);
      await refresh();
      select(joined.id);
      // A full load so Home, the sidebar and the role control all start from the role just chosen.
      // An invite from the org chart (brief 228) lands on the welcome flow.
      window.location.assign(sp.get("w") === "1" ? "/welcome" : firstLanding(preset.persona, preset.lineIds, preset.job));
    } catch (e) { setError(e); setBusy(false); }
  }

  const read = (lineNames ?? []).filter(Boolean);
  const named = read.length ? read : preset.lineNames ?? [];
  const place = preset.plant || preset.company;
  const title = preset.by
    ? place ? t("invite.title_by", { by: preset.by, place }) : t("invite.title_by_noplace", { by: preset.by })
    : place ? t("invite.title", { place }) : t("invite.title_noplace");
  const dead = inviteIsDead(error);

  return (
    <div className="flex min-h-[70vh] flex-col items-center justify-center py-8">
      <div className="w-full max-w-md">
        <LanguageSwitch className="mb-3" />
        <Card className="w-full px-6 py-6">
          <div className="mb-5 flex items-center gap-2">
            <span aria-hidden className="grid size-8 place-items-center rounded-md bg-accent font-semibold text-accent-ink">R</span>
            <span className="text-sm font-semibold tracking-tight text-ink">Racklore</span>
          </div>
          {dead ? (
            <div data-invite-dead role="alert" className="space-y-3 text-sm">
              <h1 className="text-xl font-semibold tracking-tight text-ink">{t("invite.dead_title")}</h1>
              <p className="text-ink">{t("invite.dead_why")}</p>
              <p className="font-medium text-ink">{preset.by ? t("invite.dead_next", { by: preset.by }) : t("invite.dead_next_anon")}</p>
              <p className="text-ink-muted">{t("invite.already")}</p>
              <ButtonLink href="/" className="h-11 w-full">{t("invite.open_home")}</ButtonLink>
            </div>
          ) : (
            <>
              <h1 className="text-xl font-semibold tracking-tight text-ink">{title}</h1>
              {sp.get("why") && <p data-invite-why className="mt-2 text-sm text-ink">{sp.get("why")!.slice(0, 300)}.</p>}
              <dl className="mt-4 space-y-2 text-sm">
                <Row label={t("invite.by")} data={{ "data-invite-by": true }}>{preset.by || t("invite.colleague")}</Row>
                {preset.company && preset.company !== place && <Row label={t("invite.company")} data={{ "data-invite-company": true }}>{preset.company}</Row>}
                <Row label={t("invite.role")} data={{ "data-invite-role": true }}>{t(preset.job ? `invite.job_${preset.job}` : `invite.persona_${preset.persona}`)}</Row>
                <Row label={t(preset.lineIds.length === 1 ? "invite.line" : "invite.lines")} data={{ "data-invite-lines": true }}>
                  {preset.lineIds.length === 0 ? t("invite.none_yet") : named.length ? named.join(", ") : t("invite.selected", { n: preset.lineIds.length })}
                </Row>
              </dl>
              <p className="mt-3 text-sm text-ink-muted">{preset.job ? t(`invite.hint_${preset.job}`) : `${t(`invite.persona_hint_${preset.persona}`)} ${t("invite.persona_more")}`}</p>
              <div data-invite-next className="mt-4 rounded-md border border-line bg-surface-sunken px-3 py-3 text-sm">
                <h2 className="font-semibold text-ink">{t("invite.next_title")}</h2>
                <ol className="mt-1 list-decimal space-y-1 pl-5 text-ink-muted">
                  <li>{t("invite.next_join")}</li>
                  <li>{t("invite.next_open")}</li>
                  <li>{t("invite.next_readonly")}</li>
                </ol>
              </div>
              <div className="mt-5 space-y-3">
                <Field label={t("invite.name")} hint={t("invite.name_hint")}>
                  <Input value={name} maxLength={120} autoComplete="name" className="h-11" onChange={(e) => { typed.current = true; setName(e.target.value); }} />
                </Field>
                <Button variant="primary" onClick={accept} disabled={busy} className="h-11 w-full">{busy ? t("invite.joining") : t("invite.accept")}</Button>
                {error != null && <PlainError error={error} />}
                <p className="text-center text-xs text-ink-faint">{t("invite.not_expecting")}</p>
              </div>
            </>
          )}
        </Card>
      </div>
    </div>
  );
}
