"use client";
/** Join an OEM organisation with an invite code (signup is invite-only for now). */
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, Card, CardHeader, Field, Input, PageHeader } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { redeemInvite } from "./api";

export function JoinForm() {
  const router = useRouter();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function join(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await redeemInvite(code);
      router.push("/oem");
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-lg space-y-4">
      <PageHeader title="Join your OEM organisation"
        description="Machine builders and system integrators join by invitation. Use a separate account from any plant account you have." />
      <Card>
        <CardHeader title="Invite code" />
        <form onSubmit={join} className="grid gap-3 px-4 py-3">
          <Field label="Code" hint="Starts with oem_. It works once and expires after 14 days.">
            <Input value={code} onChange={(e) => setCode(e.target.value)} required minLength={8} maxLength={200}
              autoComplete="off" spellCheck={false} className="font-mono" placeholder="oem_…" />
          </Field>
          {error != null && <ErrorNotice error={error} />}
          <Button type="submit" variant="primary" disabled={busy || code.trim().length < 8}>{busy ? "Joining…" : "Join"}</Button>
        </form>
      </Card>
    </div>
  );
}
