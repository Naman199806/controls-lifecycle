"use client";
import { useEffect, useState } from "react";
import { listPending } from "@/features/review/api";

/** Pending review proposals for the nav badge. Refetches when `key` changes (e.g. on navigation). Errors hide the badge. */
export function usePendingCount(key: string | null): { count: number | null; more: boolean } {
  const [state, setState] = useState<{ count: number | null; more: boolean }>({ count: null, more: false });
  useEffect(() => {
    let live = true;
    listPending().then(
      (page) => { if (live) setState({ count: page.items.length, more: !!page.next_cursor }); },
      () => { if (live) setState({ count: null, more: false }); },
    );
    return () => { live = false; };
  }, [key]);
  return state;
}
