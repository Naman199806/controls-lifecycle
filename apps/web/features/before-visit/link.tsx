"use client";
/** The way in from the connect page, and the link to send the shop. No account is needed to open it. */
import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/primitives";
import { useBeforeVisitT } from "@/lib/i18n/beforevisit";

export function BeforeVisitLink() {
  const { t } = useBeforeVisitT();
  const [said, setSaid] = useState<"copied" | "copy_failed" | null>(null);
  async function copy() {
    try { await navigator.clipboard.writeText(`${window.location.origin}/before-visit`); setSaid("copied"); }
    catch { setSaid("copy_failed"); }
  }
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Link className="inline-flex min-h-10 items-center text-sm text-accent-strong hover:underline" href="/before-visit">{t("beforevisit.open")}</Link>
      <Button onClick={copy}>{t("beforevisit.copy_link")}</Button>
      {said && <span role="status" className="text-sm text-ink-muted">{t(`beforevisit.${said}`)}</span>}
    </div>
  );
}
