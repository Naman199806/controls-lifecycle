"use client";
import { useState } from "react";

const KEY = "machine-record-your-name";

/** The name shown in a record's change log. Kept in this browser only; never sent anywhere but with an edit. */
export function useYourName(): [string, (v: string) => void] {
  // Read once on first render; the record only shows after it loads, so there is no server-rendered text to mismatch.
  const [name, setName] = useState(() => {
    try { return typeof window === "undefined" ? "" : window.localStorage.getItem(KEY) ?? ""; } catch { return ""; }
  });
  return [name, (v: string) => {
    setName(v);
    try { window.localStorage.setItem(KEY, v); } catch { /* storage off */ }
  }];
}

/** Move to a section of the record and put the cursor in its first field (one click from "What's missing"). */
export function goToSection(id: string): void {
  const el = document.getElementById(`record-${id}`);
  if (!el) return;
  el.scrollIntoView({ block: "start", behavior: "smooth" });
  const field = el.querySelector<HTMLElement>("input:not([type=file]), select, textarea");
  field?.focus({ preventScroll: true });
}
