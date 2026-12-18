"use client";
import { useState } from "react";
import Link from "next/link";
import { ApiError } from "@/lib/api";
import { isGenericReason } from "@/lib/api/failure-mode";
import { retryFor } from "./load-retry";
import { NextStep } from "./page-parts";

const isExpired = (e: unknown) => e instanceof ApiError && (e.code === "SESSION_EXPIRED" || e.status === 401);

function plainMessage(e: ApiError): string {
  if (e.code === "CLIENT_NETWORK") return "Cannot reach the server. Check your connection, then try again.";
  if (e.code === "CLIENT_TIMEOUT") return "This is taking too long. The server may be busy.";
  if (isExpired(e)) return "Your session ended. Sign in again to carry on.";
  // A specific reason from the API ("This label was revoked") says more than any generic line: keep it.
  const generic = isGenericReason(e.message);
  if (e.status === 403 && generic) return "You do not have access to this.";
  if (e.status === 404 && generic) return "We could not find that.";
  return e.message;
}

export function describeError(error: unknown): { message: string; code?: string; requestId?: string } {
  if (error instanceof ApiError) return { message: plainMessage(error), code: error.code, requestId: error.requestId || undefined };
  if (error instanceof Error) return { message: error.message };
  return { message: typeof error === "string" ? error : "We could not finish that. Try again." };
}

/** Brief 268: what to do next, by kind of failure. Plain words; "Try again" only shows where asking again can help. */
export function nextStepFor(error: unknown): { title: string; why: string } {
  if (error instanceof ApiError) {
    if (isExpired(error)) return { title: "Sign in again", why: "You will come back to this page, and what you typed is saved." };
    if (error.status === 403) return { title: "Ask an admin for access", why: "Your role cannot open this. Nothing was changed." };
    if (error.status === 404) return { title: "Go back to Home", why: "It may have been moved or removed. Search finds it if it still exists." };
    if (error.code === "CLIENT_TIMEOUT") return { title: "Try again in a moment", why: "The server is slow right now. Nothing you did was lost." };
    if (error.status === 0) return { title: "Check your connection", why: "When you are back online, try again. Anything you typed is kept." };
    if (error.status >= 500) return { title: "Try again, or come back in a few minutes", why: "This is on our side. Nothing you did was lost." };
  }
  return { title: "Try again, or go back to Home", why: "Nothing you did was lost." };
}

function NextStepLine({ error }: { error: unknown }) {
  const n = nextStepFor(error);
  const expired = isExpired(error);
  const href = expired && typeof window !== "undefined" ? `/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}` : "/";
  return (
    <div className="mt-2 text-ink">
      <NextStep title={n.title} why={n.why}
        action={<Link href={href} className="inline-flex h-8 items-center rounded-md border border-line-strong bg-surface px-2.5 text-xs font-medium text-ink hover:bg-surface-sunken md:h-7">{expired ? "Sign in" : "Go to Home"}</Link>} />
    </div>
  );
}

export function ErrorNotice({ error, className = "" }: { error: unknown; className?: string }) {
  // Codes and request ids stay off the screen (docs/voice.md). "Copy details" puts them on the clipboard for support.
  const { message, code, requestId } = describeError(error);
  const [copied, setCopied] = useState(false);
  // Only where asking again can change the answer: no connection, or the server failed. Not for "not found" or "not allowed".
  const passing = error instanceof ApiError && (error.status >= 500 || (error.status === 0 && error.code !== "CLIENT_NOT_CONFIGURED"));
  const retry = passing ? retryFor(error) : undefined;
  const details = [`message: ${message}`, code && `code: ${code}`, requestId && `request_id: ${requestId}`].filter(Boolean).join("\n");

  async function copy() {
    try {
      await navigator.clipboard.writeText(details);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard unavailable */
    }
  }

  return (
    <div role="alert" className={`rounded-lg border border-danger/40 bg-danger-soft px-4 py-3 text-sm text-danger ${className}`}>
      <p className="font-medium">{message}</p>
      {retry && (
        <button type="button" onClick={retry} className="mr-2 mt-2 h-8 rounded-md border border-danger/40 bg-surface px-2.5 text-xs font-medium text-danger hover:bg-danger-soft md:h-7">
          Try again
        </button>
      )}
      <button type="button" onClick={copy} className="mt-2 h-8 rounded-md border border-danger/40 bg-surface px-2.5 text-xs font-medium text-danger hover:bg-danger-soft md:h-7">
        {copied ? "Copied" : "Copy details"}
      </button>
      <NextStepLine error={error} />
    </div>
  );
}
