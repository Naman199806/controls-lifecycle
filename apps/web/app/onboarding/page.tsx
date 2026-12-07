"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { ErrorNotice } from "@/components/ui/error-notice";
import { createTenant } from "@/features/tenants/api";
import { useTenant } from "@/features/tenants/tenant-provider";

/** First sign-in with no company: create one (the caller becomes its owner), then go to /plants. */
export default function OnboardingPage() {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const { refresh, select } = useTenant();
  const router = useRouter();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true); setError(null);
    try {
      const t = await createTenant(name.trim());
      await refresh();
      select(t.id);
      router.replace("/plants");
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-md space-y-3 border border-slate-300 bg-white p-6">
      <h1 className="text-lg font-semibold">Set up your company</h1>
      <p className="text-slate-600">Your plants, machines and storerooms live inside a company workspace. You will be its owner and can invite your team next.</p>
      <form onSubmit={submit} className="space-y-2">
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">Company name</span>
          <input autoFocus required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Plastics" className="border border-slate-400 px-2 py-1" />
        </label>
        <button type="submit" disabled={busy || !name.trim()} className="bg-sky-800 px-3 py-1 text-white disabled:opacity-50">{busy ? "Creating…" : "Create company"}</button>
      </form>
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}
