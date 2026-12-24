"use client";
import { useRef, useState } from "react";
import { saveItems, loadItems } from "@/lib/store";
import { importStoreroom, matchSpares } from "@/lib/api";
import type { Device, Match, StoreroomItem } from "@/lib/types";

/** Storeroom CSV upload + spare matching. Errors are kept as `unknown` for ErrorNotice. */
export function useStoreroom(devices: Device[]) {
  const [items, setItems] = useState<StoreroomItem[]>(() => (typeof window === "undefined" ? [] : loadItems()));
  const [matches, setMatches] = useState<Match[] | null>(null);
  const [rejected, setRejected] = useState<{ row: number; reason: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const csvInput = useRef<HTMLInputElement>(null);

  /** True when the file was read, so the caller may save it. */
  async function upload(file: File | undefined): Promise<boolean> {
    if (!file) return false;
    setError(null);
    if (!file.name.toLowerCase().endsWith(".csv")) { setError(new Error("Storeroom file must be a .csv")); return false; }
    setBusy(true);
    try {
      const imp = await importStoreroom(file);
      const m = devices.length ? await matchSpares(devices, imp.items) : null;
      saveItems(imp.items);
      setItems(imp.items);
      setRejected(imp.rejected);
      setMatches(m);
      return true;
    } catch (e) {
      setError(e);
      return false;
    } finally {
      setBusy(false);
      if (csvInput.current) csvInput.current.value = "";
    }
  }

  return { items, matches, rejected, busy, error, csvInput, upload };
}
