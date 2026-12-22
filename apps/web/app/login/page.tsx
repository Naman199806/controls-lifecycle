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

function Notice({ tone, children }: { tone: "danger" | "success" | "info"; children: React.ReactNode }) {
  const cls = { danger: "border-danger/40 bg-danger-soft text-danger", success: "border-success/40 bg-success-soft text-success", info: "border-info/30 bg-info-soft text-ink" }[tone];
  return <div role={tone === "danger" ? "alert" : "status"} className={`rounded-md border px-3 py-2 text-sm ${cls}`}>{children}</div>;
}

function LoginForm() {
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(params.get("error"));
  const [sso, setSso] = useState<{ email: string; view: SsoView } | null>(null);
  const lookup = ssoLookupEmail(email);

  // Does this address's domain sign in through SSO? Asked 500 ms after typing stops (and on blur);
  // a failed lookup leaves email sign-in as it is.
  useEffect(() => {
    if (!AUTH_ENABLED || !lookup || sso?.email === lookup) return;
    let live = true;
    const t = setTimeout(async () => {
      const d = await discoverSso(lookup, `${window.location.origin}/auth/callback?next=${encodeURIComponent(next)}`, (path, o) => api.get(path, o));
      if (live) setSso({ email: lookup, view: ssoView(d) });
    }, 500);
    return () => { live = false; clearTimeout(t); };
  }, [lookup, next, sso?.email]);
  const view: SsoView = sso && sso.email === lookup ? sso.view : { mode: "email" };

  if (!AUTH_ENABLED) {
    return (
      <div className="space-y-4">
        <Notice tone="info">
          <p className="font-medium">Demo mode: no sign-in needed</p>
          <p className="mt-1 text-ink-muted">This build runs on synthetic sample data in your browser. Sign-in turns on when Supabase is configured.</p>
        </Notice>
        <ButtonLink href={next} variant="primary" className="w-full">Enter demo</ButtonLink>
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
    if (error) setError(error.message);
    else setSent(true);
  }

  async function google() {
    setError(null);
    const { error } = await (await supabaseBrowser())!.auth.signInWithOAuth({ provider: "google", options: { redirectTo: callback() } });
    if (error) setError(error.message);
  }

  return (
    <div className="space-y-4">
      {error && <Notice tone="danger">{error}</Notice>}
      {sent ? (
        <Notice tone="success">Check <span className="font-medium">{email}</span> for a sign-in link. You can close this tab.</Notice>
      ) : (
        <form onSubmit={magicLink} className="space-y-3">
          <Field label="Work email">
            <Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
              placeholder="you@plant.example" autoComplete="email" />
          </Field>
          {view.mode === "sso-only" ? (
            <>
              <ButtonLink href={view.url} variant="primary" className="w-full">{view.label}</ButtonLink>
              <p className="text-xs text-ink-muted">Your organization requires single sign-on for this address.</p>
            </>
          ) : (
            <Button type="submit" variant="primary" disabled={busy} className="w-full">
              {busy ? "Sending…" : "Email me a sign-in link"}
            </Button>
          )}
        </form>
      )}
      {view.mode !== "sso-only" && (
        <>
          <div className="flex items-center gap-3 text-xs text-ink-faint">
            <span className="h-px flex-1 bg-line" />or<span className="h-px flex-1 bg-line" />
          </div>
          {view.mode === "sso-optional" && <ButtonLink href={view.url} className="w-full">{view.label}</ButtonLink>}
          <Button onClick={google} className="w-full">Continue with Google</Button>
        </>
      )}
    </div>
  );
}

export default function LoginPage() {
  return (
    <div data-bare-page className="-mx-4 -my-5 flex min-h-screen items-center justify-center px-4 py-10 md:-mx-8 md:-my-7"><BarePage />
      <div className="w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center text-center">
          <Wordmark size="lg" />
          <p className="mt-3 text-sm text-ink-muted">
            Know which controls parts in your plant are End of Life, Discontinued or missing a spare, before they fail.
          </p>
        </div>
        <Card className="px-5 py-5">
          <h1 className="mb-4 text-base font-semibold text-ink">Sign in</h1>
          <Suspense fallback={null}><LoginForm /></Suspense>
        </Card>
        <p className="mt-4 text-center text-xs text-ink-faint">Read-only toward your plant systems. Nothing is written to a PLC, MES or CMMS.</p>
      </div>
    </div>
  );
}
