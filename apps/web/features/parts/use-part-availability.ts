"use client";
import { useEffect, useState } from "react";
import { availability } from "./api";
import type { PartAvailabilityItem } from "./types";

export type AvailabilityState =
  | { state: "loading" }
  | { state: "error"; error: unknown }
  | { state: "done"; item: PartAvailabilityItem };

/** Availability of one part for a plant (null: every plant). Joins the screen's one batched call. */
export function usePartAvailability(catalog: string | null | undefined, plantId: string | null | undefined): AvailabilityState {
  const [s, setS] = useState<{ key: string; value: AvailabilityState }>({ key: "", value: { state: "loading" } });
  const key = `${plantId ?? ""}|${catalog ?? ""}`;
  useEffect(() => {
    if (!catalog || !catalog.trim()) return;
    let live = true;
    availability.load(catalog, plantId ?? null).then(
      (item) => { if (live) setS({ key, value: { state: "done", item } }); },
      (error) => { if (live) setS({ key, value: { state: "error", error } }); },
    );
    return () => { live = false; };
  }, [key, catalog, plantId]);
  return s.key === key ? s.value : { state: "loading" };
}
