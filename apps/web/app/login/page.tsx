"use client";
import { BarePage } from "@/components/shell/bare-page";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AUTH_ENABLED } from "@/lib/auth/config";
import { supabaseBrowser } from "@/lib/auth/browser-client";
import { safeNext } from "@/lib/auth/paths";
import { discoverSso, ssoLookupEmail, ssoView, type SsoView } from "@/lib/auth/sso";
import { api } from "@/lib/api";
import { Button, ButtonLink, Card, Field, Input } from "@/components/ui/primitives";
import { Wordmark } from "@/components/shell/wordmark";
import { LanguageSwitch } from "@/features/signin/language-switch";
import { sendErrorKey } from "@/features/signin/logic";
import { parseInvitePreset } from "@/features/line-members/invite-logic";
import { useSigninT } from "@/lib/i18n/signin";

function Notice({ tone, children }: { tone: "danger" | "success" | "info"; children: React.ReactNode }) {
  const cls = { danger: "border-danger/40 bg-danger-soft text-danger", success: "border-success/40 bg-success-soft text-success", info: "border-info/30 bg-info-soft text-ink" }[tone];
  return <div role={tone === "danger" ? "alert" : "status"} className={`rounded-md border px-3 py-2 text-sm ${cls}`}>{children}</div>;
}

/** Brief 385: somebody who followed an invite meets it before the sign-in form asks for anything. From the link alone. */
function Invited({ next }: { next: string }) {
  const { t } = useSigninT();
  if (!next.startsWith("/invite/")) return null;
  const q = new URLSearchParams(next.split("?")[1] ?? "");
  const { by, company, plant } = parseInvitePreset((k) => q.get(k));
  const place = plant || company;
  if (!place) return null;
  return (
    <Notice tone="info">
      <p data-invited className="font-medium">{by ? t("login.invited", { by, place }) : t("login.invited_anon", { place })}</p>
      <p className="mt-1 text-ink-muted">{t("login.invited_body")}</p>
    </Notice>
  );
}

function LoginForm() {
  const { t } = useSigninT();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  // Message keys, never the text in the address: that is in one language, and anyone can write it.
  const [error, setError] = useState<string | null>(params.get("error") ? "login.err_link" : null);
  const [sso, setSso] = useState<{ email: string; view: SsoView; provider?: string | null } | null>(null);
  const lookup = ssoLookupEmail(email);

  // Does this address's domain sign in through SSO? Asked 500 ms after typing stops (and on blur);
  // a failed lookup leaves email sign-in as it is.
  useEffect(() => {
    if (!AUTH_ENABLED || !lookup || sso?.email === lookup) return;
    let live = true;
    const t = setTimeout(async () => {
      const d = await discoverSso(lookup, `${window.location.origin}/auth/callback?next=${encodeURIComponent(next)}`, (path, o) => api.get(path, o));
      if (live) setSso({ email: lookup, view: ssoView(d), provider: d?.provider_name });
    }, 500);
    return () => { live = false; clearTimeout(t); };
  }, [lookup, next, sso?.email]);
  const view: SsoView = sso && sso.email === lookup ? sso.view : { mode: "email" };

  const ssoText = sso?.provider ? t("login.sso_named", { provider: sso.provider }) : t("login.sso");
  const [beforeEmail, afterEmail] = t("login.check").split("{email}");

  if (!AUTH_ENABLED) {
    return (
      <div className="space-y-4">
        <Notice tone="info">
          <p className="font-medium">{t("login.demo_title")}</p>
          <p className="mt-1 text-ink-muted">{t("login.demo_body")}</p>
        </Notice>
        <ButtonLink href={next} variant="primary" className="w-full">{t("login.enter_demo")}</ButtonLink>
      </div>
    );
  }

  const callback = () => `${window.location.origin}/auth/callback?next=${encodeURIComponent(next)}`;

  async function magicLink(e: React.FormEvent) {
    e.preventDefault();
    if (view.mode === "sso-only") { window.location.assign(view.url); return; }
    setBusy(true);
    setError(null);
    const { error } = await (await supabaseBrowser())!.auth.signInWithOtp({ email, options: { emailRedirectTo: callback() } });
    setBusy(false);
    if (error) setError(sendErrorKey(error));
    else setSent(true);
  }

  async function google() {
    setError(null);
    const { error } = await (await supabaseBrowser())!.auth.signInWithOAuth({ provider: "google", options: { redirectTo: callback() } });
    if (error) setError("login.err_google");
  }

  return (
    <div className="space-y-4">
      <Invited next={next} />
      {error && <Notice tone="danger">{t(error)}</Notice>}
      {sent ? (
        <Notice tone="success">{beforeEmail}<span className="font-medium">{email}</span>{afterEmail}</Notice>
      ) : (
        <form onSubmit={magicLink} className="space-y-3">
          <Field label={t("login.email")}>
            <Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
              placeholder={t("login.email_ph")} autoComplete="email" />
          </Field>
          {view.mode === "sso-only" ? (
            <>
              <ButtonLink href={view.url} variant="primary" className="w-full">{ssoText}</ButtonLink>
              <p className="text-xs text-ink-muted">{t("login.sso_required")}</p>
            </>
          ) : (
            <Button type="submit" variant="primary" disabled={busy} className="w-full">
              {busy ? t("login.sending") : t("login.send")}
            </Button>
          )}
        </form>
      )}
      {view.mode !== "sso-only" && (
        <>
          <div className="flex items-center gap-3 text-xs text-ink-faint">
            <span className="h-px flex-1 bg-line" />{t("login.or")}<span className="h-px flex-1 bg-line" />
          </div>
          {view.mode === "sso-optional" && <ButtonLink href={view.url} className="w-full">{ssoText}</ButtonLink>}
          <Button onClick={google} className="w-full">{t("login.google")}</Button>
        </>
      )}
    </div>
  );
}

export default function LoginPage() {
  const { t } = useSigninT();
  return (
    <div data-bare-page className="-mx-4 -my-5 flex min-h-screen items-center justify-center px-4 py-10 md:-mx-8 md:-my-7"><BarePage />
      <div className="w-full max-w-sm">
        <LanguageSwitch className="mb-4" />
        <div className="mb-6 flex flex-col items-center text-center">
          <Wordmark size="lg" />
          <p data-pitch className="mt-3 text-sm text-ink-muted">{t("login.pitch")}</p>
        </div>
        <Card className="px-5 py-5">
          <h1 className="mb-4 text-base font-semibold text-ink">{t("login.title")}</h1>
          <Suspense fallback={null}><LoginForm /></Suspense>
        </Card>
      </div>
    </div>
  );
}
