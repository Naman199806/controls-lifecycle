"use client";
import { useEffect } from "react";
import { take, type Slot } from "./handoff";

/** Call `use` with the file handed to this screen, once it is `ready` for one. */
export function useHandoff(slot: Slot, use: (file: File) => void, ready = true): void {
  useEffect(() => {
    if (!ready) return;
    const file = take(slot);
    if (file) use(file);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per arrival, not per new callback
  }, [slot, ready]);
}
