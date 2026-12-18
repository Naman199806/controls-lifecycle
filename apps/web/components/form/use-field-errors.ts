"use client";
import { useRef, useState, type FormEvent } from "react";
import { errorSummary, fieldId, visibleError } from "./logic";

/**
 * Blur/submit error display for forms whose values are not flat strings (numbers, lists, checkboxes), which `useForm`
 * does not fit. Give it the errors you computed (keyed by field, in `order`); it shows each one after blur or a submit
 * attempt, builds the summary, and moves focus to the summary when a submit is blocked.
 */
export function useFieldErrors(formId: string, errors: Record<string, string | undefined>, order: string[]) {
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [submitted, setSubmitted] = useState(false);
  const summaryRef = useRef<HTMLDivElement>(null);
  const invalid = order.some((k) => errors[k]);
  return {
    summaryRef,
    id: (k: string) => fieldId(formId, k),
    touch: (k: string) => setTouched((t) => (t[k] ? t : { ...t, [k]: true })),
    errorFor: (k: string) => visibleError(errors, touched, submitted, k),
    summary: submitted ? errorSummary(formId, errors, order) : [],
    invalid,
    reset: () => { setTouched({}); setSubmitted(false); },
    /** Wrap the real save: when invalid, show the summary and focus it instead of saving. */
    handleSubmit: (save: () => void | Promise<void>) => async (e: FormEvent) => {
      e.preventDefault();
      setSubmitted(true);
      if (invalid) { queueMicrotask(() => summaryRef.current?.focus()); return; }
      await save();
    },
  };
}
