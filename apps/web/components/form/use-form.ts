"use client";
import { useCallback, useMemo, useRef, useState, type FormEvent } from "react";
import { errorSummary, fieldId, isDirty, validate, visibleError, type Schema } from "./logic";

/** Values are strings (as inputs hold them). Validation runs on every change; errors only show after blur or submit. */
export function useForm<V extends Record<string, string>>(formId: string, schema: Schema<V>, initial: V) {
  const [values, setValues] = useState<V>(initial);
  const [saved, setSaved] = useState<V>(initial);
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [submitted, setSubmitted] = useState(false);
  const errors = useMemo(() => validate(schema, values) as Record<string, string | undefined>, [schema, values]);
  const order = useMemo(() => Object.keys(schema), [schema]);
  const summaryRef = useRef<HTMLDivElement>(null);
  const set = useCallback(<K extends keyof V>(key: K, value: V[K]) => setValues((v) => ({ ...v, [key]: value })), []);
  /** Prefill after mount (smart defaults): changes the values and the saved baseline, so the form is not "unsaved". */
  const prefill = useCallback((part: Partial<V>) => { setValues((v) => ({ ...v, ...part })); setSaved((v) => ({ ...v, ...part })); }, []);
  const bind = (key: keyof V & string) => ({
    value: values[key], onChange: (e: { target: { value: string } }) => set(key, e.target.value as V[typeof key]),
    onBlur: () => setTouched((t) => ({ ...t, [key]: true })),
  });
  const errorFor = (key: string) => visibleError(errors, touched, submitted, key);
  const summary = submitted ? errorSummary(formId, errors, order) : [];
  /** Wrap the real save. When invalid it shows the summary and moves focus to it; the save is not called. */
  const handleSubmit = (save: (values: V) => void | Promise<void>) => async (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (Object.keys(errors).length) { queueMicrotask(() => summaryRef.current?.focus()); return; }
    await save(values);
  };
  return {
    values, set, prefill, bind, errors, errorFor, summary, summaryRef, handleSubmit, fieldId: (k: string) => fieldId(formId, k),
    dirty: isDirty(saved, values), markSaved: () => setSaved(values), reset: () => { setValues(saved); setTouched({}); setSubmitted(false); },
  };
}
