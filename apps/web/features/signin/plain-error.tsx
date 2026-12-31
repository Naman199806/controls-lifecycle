"use client";
/** Brief 385: what goes wrong on the first pages is said in the person's language. In English these are the app's usual
 *  notices, with the server's own reason; in Spanish our sentence for that kind of failure. */
import Link from "next/link";
import { useState } from "react";
import { describeError, ErrorNotice } from "@/components/ui/error-notice";
import { RouteError } from "@/components/ui/route-error";
import { useSigninT } from "@/lib/i18n/signin";
import { errorKey } from "./logic";

const BTN = "inline-flex min-h-11 items-center rounded-md border border-danger/40 bg-surface px-3 text-xs font-medium text-danger hover:bg-danger-soft md:min-h-8";

export function PlainError({ error, text }: { error: unknown; /** Already in the person's language. */ text?: string }) {
  const { t, locale } = useSigninT();
  const [copied, setCopied] = useState(false);
  if (locale === "en") return <ErrorNotice error={text ?? error} />;
  const key = errorKey(error);
  const { message, code, requestId } = describeError(error);
  const copy = () => void navigator.clipboard
    .writeText([`message: ${message}`, code && `code: ${code}`, requestId && `request_id: ${requestId}`].filter(Boolean).join("\n"))
    .then(() => setCopied(true), () => {});
  return (
    <div role="alert" className="rounded-lg border border-danger/40 bg-danger-soft px-4 py-3 text-sm text-danger">
      <p className="font-medium">{text ?? t(key)}</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {key === "err.session" && typeof window !== "undefined" && (
          <Link href={`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`} className={BTN}>{t("err.sign_in")}</Link>
        )}
        <button type="button" onClick={copy} className={BTN}>{copied ? t("err.copied") : t("err.copy")}</button>
      </div>
    </div>
  );
}

export function PageError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const { t, locale } = useSigninT();
  if (locale === "en") return <RouteError error={error} onRetry={reset} />;
  const btn = "inline-flex min-h-11 items-center rounded-md border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-sunken";
  return (
    <div data-route-error className="mx-auto max-w-xl space-y-3 py-10">
      <h1 className="text-lg font-semibold text-ink">{t("err.page_title")}</h1>
      <p className="text-ink-muted">{t("err.page_body")}</p>
      <PlainError error={error} />
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={reset} className={btn}>{t("err.retry")}</button>
        <Link href="/" className={btn}>{t("err.home")}</Link>
      </div>
    </div>
  );
}
