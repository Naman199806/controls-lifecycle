"use client";
import { Suspense, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { ErrorNotice } from "@/components/ui/error-notice";
import { acceptInvite } from "@/features/tenants/api";
import { useTenant } from "@/features/tenants/tenant-provider";

/** Landing page for an invite link: the signed-in user joins the company. */
function InviteInner() {
  const { token } = useParams<{ token: string }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const { refresh, select } = useTenant();
  const router = useRouter();

  async function accept() {
    setBusy(true); setError(null);
    try {
      const t = await acceptInvite(token);
      await refresh();
      select(t.id);
      router.replace("/plants");
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-md space-y-3 border border-slate-300 bg-white p-6">
      <h1 className="text-lg font-semibold">Join a company</h1>
      <p className="text-slate-600">You were invited to a company workspace in Controls Lifecycle.</p>
      <button type="button" onClick={accept} disabled={busy} className="bg-sky-800 px-3 py-1 text-white disabled:opacity-50">{busy ? "Joining…" : "Accept invite"}</button>
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

export default function InvitePage() {
  return <Suspense fallback={null}><InviteInner /></Suspense>;
}
