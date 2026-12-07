"use client";
import { Suspense, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card } from "@/components/ui/primitives";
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
    <div className="flex min-h-[70vh] items-center justify-center py-8">
      <Card className="w-full max-w-md px-6 py-6">
        <div className="mb-5 flex items-center gap-2">
          <span aria-hidden className="grid size-8 place-items-center rounded-md bg-accent font-semibold text-accent-ink">R</span>
          <span className="text-sm font-semibold tracking-tight text-ink">Racklore</span>
        </div>
        <h1 className="text-xl font-semibold tracking-tight text-ink">Join a company</h1>
        <p className="mt-2 text-sm text-ink-muted">
          You were invited to a company workspace in Racklore. Accepting gives you access to its plants,
          installed base and review queue, with the role the inviter chose.
        </p>
        <div className="mt-5 space-y-3">
          <Button variant="primary" onClick={accept} disabled={busy} className="h-10 w-full">{busy ? "Joining…" : "Accept invite"}</Button>
          {error != null && <ErrorNotice error={error} />}
          <p className="text-center text-xs text-ink-faint">Not expecting this? Close the page; nothing changes until you accept.</p>
        </div>
      </Card>
    </div>
  );
}

export default function InvitePage() {
  return <Suspense fallback={null}><InviteInner /></Suspense>;
}
