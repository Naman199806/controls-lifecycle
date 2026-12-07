"use client";
import { useState } from "react";
import { ApiError } from "@/lib/api";

export function describeError(error: unknown): { message: string; code?: string; requestId?: string } {
  if (error instanceof ApiError) return { message: error.message, code: error.code, requestId: error.requestId || undefined };
  if (error instanceof Error) return { message: error.message };
  return { message: typeof error === "string" ? error : "Something went wrong" };
}

export function ErrorNotice({ error, className = "" }: { error: unknown; className?: string }) {
  const { message, code, requestId } = describeError(error);
  const [copied, setCopied] = useState(false);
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
      {(code || requestId) && (
        <p className="mt-1 break-all text-xs text-ink-muted">
          {code && <>Code: <code className="font-mono text-ink">{code}</code></>}
          {code && requestId && " · "}
          {requestId && <>Request ID: <code className="font-mono text-ink">{requestId}</code></>}
        </p>
      )}
      <button type="button" onClick={copy} className="mt-2 h-8 rounded-md border border-danger/40 bg-surface px-2.5 text-xs font-medium text-danger hover:bg-danger-soft md:h-7">
        {copied ? "Copied" : "Copy details"}
      </button>
    </div>
  );
}
