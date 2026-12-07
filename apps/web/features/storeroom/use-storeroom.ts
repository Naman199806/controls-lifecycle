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

  async function upload(file: File | undefined) {
    if (!file) return;
    setError(null);
    if (!file.name.toLowerCase().endsWith(".csv")) return setError(new Error("Storeroom file must be a .csv"));
    setBusy(true);
    try {
      const imp = await importStoreroom(file);
      const m = await matchSpares(devices, imp.items);
      saveItems(imp.items);
      setItems(imp.items);
      setRejected(imp.rejected);
      setMatches(m);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
      if (csvInput.current) csvInput.current.value = "";
    }
  }

  return { items, matches, rejected, busy, error, csvInput, upload };
}
