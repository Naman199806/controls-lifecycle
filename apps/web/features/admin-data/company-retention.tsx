"use client";
/** Retention, export and deletion on the public trust page (brief 303): the defaults for any visitor, and a signed-in
 *  person's own company settings. Nothing is asked of the API for a visitor who is not signed in. */
import { useState, useEffect } from "react";
import { Card, CardHeader } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { getReadingRetention, getRecordRetention } from "./api";
import { DEFAULT_RETENTION } from "./logic";
import type { RetentionLine } from "./types";
import { useTenant } from "@/features/tenants/tenant-provider";

export function CompanyRetention() {
  const signedIn = useAuth()?.user != null;
  const company = useTenant().active?.id ?? null;                // signed in without one: nothing of theirs to read
  const [own, setOwn] = useState<RetentionLine[] | null>(null);

  useEffect(() => {
    if (API_CONFIGURED && (!signedIn || !company)) return;
    let gone = false;
    Promise.all([getReadingRetention(), getRecordRetention()]).then(
      ([a, b]) => { if (!gone) setOwn([...a.lines, ...b.lines]); },
      () => {},                                       // the defaults stay
    );
    return () => { gone = true; };
  }, [signedIn, company]);

  const lines = own ?? DEFAULT_RETENTION;
  return (
    <Card>
      <CardHeader title="Your data: how long it is kept, and how to take it with you"
        subtitle={own ? "Your company's settings. An admin changes them in Settings > Security." : "The defaults. Each company can change them; sign in to see yours."} />
      <ul className="divide-y divide-line" aria-label="Data retention">
        {lines.map((l) => (
          <li key={l.data} className="px-4 py-2 text-sm"><span className="font-medium text-ink">{l.data}:</span> {l.kept}<span className="text-ink-muted"> — {l.detail}</span></li>
        ))}
      </ul>
      <p className="border-t border-line px-4 py-3 text-sm text-ink-muted">
        An admin can export everything at any time (CSV, Parquet for readings, files and photos, with checksums).
        Deleting the company takes two admins and a 7-day hold, and ends with a signed certificate listing what was removed.
        Backups are not edited; they expire on the date the certificate names.
      </p>
    </Card>
  );
}
