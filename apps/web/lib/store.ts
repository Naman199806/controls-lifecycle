"use client";
import { useEffect, useState } from "react";
import { API_CONFIGURED } from "./api";
import { MOCK_RESULT } from "./mock";
import type { IngestResult } from "./types";

const KEY = "cl.ingestResult";

export function saveResult(r: IngestResult) {
  sessionStorage.setItem(KEY, JSON.stringify(r));
}

const NOTHING_UPLOADED: IngestResult = {
  source_type: "l5x", controller: { name: "", processor_type: null, firmware: null }, devices: [], warnings: [],
};

/** What to show before anything is uploaded: the sample project offline, nothing against a real API. */
export function noUploadResult(apiConfigured: boolean): IngestResult {
  return apiConfigured ? NOTHING_UPLOADED : MOCK_RESULT;
}

function load(): IngestResult {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (raw) return JSON.parse(raw) as IngestResult;
  } catch {
    /* fall through */
  }
  return noUploadResult(API_CONFIGURED);
}

/** Current result: last upload this session, else noUploadResult(). `ready` is false until hydrated. */
export function useResult(): { result: IngestResult; ready: boolean; isMock: boolean } {
  const [state, setState] = useState<{ result: IngestResult; ready: boolean }>({ result: MOCK_RESULT, ready: false });
  useEffect(() => {
    // sessionStorage is only readable on the client, so hydrate after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setState({ result: load(), ready: true });
  }, []);
  return { ...state, isMock: state.result === MOCK_RESULT };
}

// ---- storeroom items (v2): kept per session so the copilot on device pages can see them ----
import type { StoreroomItem } from "./types";

const ITEMS_KEY = "cl.storeroomItems";

export function saveItems(items: StoreroomItem[]) {
  sessionStorage.setItem(ITEMS_KEY, JSON.stringify(items));
}

export function loadItems(): StoreroomItem[] {
  try {
    const raw = sessionStorage.getItem(ITEMS_KEY);
    if (raw) return JSON.parse(raw) as StoreroomItem[];
  } catch {
    /* ignore */
  }
  return [];
}
