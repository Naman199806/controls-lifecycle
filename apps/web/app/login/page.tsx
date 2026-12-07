"use client";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { AUTH_ENABLED } from "@/lib/auth/config";
import { supabaseBrowser } from "@/lib/auth/browser-client";
import { safeNext } from "@/lib/auth/paths";

function LoginForm() {
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(params.get("error"));

  if (!AUTH_ENABLED) {
    return (
      <div className="rounded border border-amber-300 bg-amber-50 p-4 text-sm">
        <p className="font-medium">Sign-in is off (mock mode).</p>
        <p className="mt-1">Set NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY to require login. Until then the app uses offline sample data.</p>
        <Link href={next} className="mt-3 inline-block text-blue-700 underline">Continue to the app</Link>
      </div>
    );
  }

  const callback = () => `${window.location.origin}/auth/callback?next=${encodeURIComponent(next)}`;

  async function magicLink(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const { error } = await supabaseBrowser()!.auth.signInWithOtp({ email, options: { emailRedirectTo: callback() } });
    setBusy(false);
    if (error) setError(error.message);
    else setSent(true);
  }

  async function google() {
    setError(null);
    const { error } = await supabaseBrowser()!.auth.signInWithOAuth({ provider: "google", options: { redirectTo: callback() } });
    if (error) setError(error.message);
  }

  return (
    <div className="space-y-4">
      {error && <p role="alert" className="rounded border border-red-300 bg-red-50 p-2 text-sm text-red-800">{error}</p>}
      {sent ? (
        <p className="rounded border border-green-300 bg-green-50 p-3 text-sm">Check {email} for a sign-in link. You can close this tab.</p>
      ) : (
        <form onSubmit={magicLink} className="space-y-2">
          <label htmlFor="email" className="block text-sm font-medium">Work email</label>
          <input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
            className="w-full rounded border px-3 py-2" placeholder="you@plant.example" autoComplete="email" />
          <button type="submit" disabled={busy} className="w-full rounded bg-blue-700 px-3 py-2 text-white disabled:opacity-50">
            {busy ? "Sending…" : "Email me a sign-in link"}
          </button>
        </form>
      )}
      <div className="text-center text-xs text-gray-500">or</div>
      <button type="button" onClick={google} className="w-full rounded border px-3 py-2">Continue with Google</button>
    </div>
  );
}

export default function LoginPage() {
  return (
    <div className="mx-auto mt-10 max-w-sm">
      <h1 className="mb-4 text-xl font-semibold">Sign in</h1>
      <Suspense fallback={null}><LoginForm /></Suspense>
    </div>
  );
}
