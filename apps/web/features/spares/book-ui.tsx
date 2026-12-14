"use client";
import { useState } from "react";
import { describeError } from "@/components/ui/error-notice";

/** Runs an action, then reloads; shows its failure in words. */
export function useAction(reload?: () => void) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    try {
      const out = await fn();
      reload?.();
      return out;
    } catch (e) {
      setError(describeError(e).message);
      return undefined;
    } finally {
      setBusy(false);
    }
  }
  return { run, error, busy };
}

export function Problem({ text }: { text: string | null }) {
  return text ? (
    <p role="alert" className="mt-2 rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-sm text-danger">{text}</p>
  ) : null;
}
