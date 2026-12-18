"use client";
import { useCallback, useEffect, useState } from "react";
import { deleteTemplate, loadEntries, loadTemplates, recordEntry, saveTemplate, templatesFor, type Entry, type Template } from "./logic";

/**
 * History and templates for one form, kept in this browser. Read after mount so the server and client markup match.
 * `now` is read once on mount: the 30-day window does not need to move while a form is open.
 */
export function useSmartDefaults(form: string, user: string) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [now, setNow] = useState(0);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    try {
      const t = Date.now();
      /* eslint-disable react-hooks/set-state-in-effect */
      setNow(t); setEntries(loadEntries(window.localStorage, form, t)); setTemplates(loadTemplates(window.localStorage, form));
    } catch { /* storage blocked: no defaults, the form still works */ }
    setReady(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, [form]);
  const remember = useCallback((values: Record<string, string>) => {
    try {
      const t = Date.now();
      recordEntry(window.localStorage, form, user, values, t);
      setEntries(loadEntries(window.localStorage, form, t)); setNow(t);
    } catch { /* ignore */ }
  }, [form, user]);
  const saveAs = useCallback((name: string, values: Record<string, string>, shared: boolean) => {
    try { const t = saveTemplate(window.localStorage, form, user, name, values, shared, Date.now()); setTemplates(loadTemplates(window.localStorage, form)); return t; } catch { return null; }
  }, [form, user]);
  const remove = useCallback((id: string) => {
    try { deleteTemplate(window.localStorage, form, user, id); setTemplates(loadTemplates(window.localStorage, form)); } catch { /* ignore */ }
  }, [form, user]);
  return { ready, now, entries, templates: templatesFor(templates, user), remember, saveAs, removeTemplate: remove };
}
