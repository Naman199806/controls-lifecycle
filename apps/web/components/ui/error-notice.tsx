"use client";
import { useState } from "react";
import { ApiError } from "@/lib/api";
import { retryFor } from "./load-retry";

export function describeError(error: unknown): { message: string; code?: string; requestId?: string } {
  if (error instanceof ApiError) return { message: error.code === "CLIENT_NETWORK" ? "Cannot reach the server. Check your connection, then try again." : error.message, code: error.code, requestId: error.requestId || undefined };
  if (error instanceof Error) return { message: error.message };
  return { message: typeof error === "string" ? error : "We could not finish that. Try again." };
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
    </div>
  );
}
