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
    <div role="alert" className={`border border-red-300 bg-red-50 p-2 text-red-800 ${className}`}>
      <p className="font-medium">{message}</p>
      {(code || requestId) && (
        <p className="mt-1 text-xs">
          {code && <>Code: <code>{code}</code></>}
          {code && requestId && " · "}
          {requestId && <>Request ID: <code>{requestId}</code></>}
        </p>
      )}
      <button type="button" onClick={copy} className="mt-1 border border-red-300 bg-white px-2 py-0.5 text-xs hover:bg-red-100">
        {copied ? "Copied" : "Copy details"}
      </button>
    </div>
  );
}
