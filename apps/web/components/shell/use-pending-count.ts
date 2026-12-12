"use client";
import { useEffect, useState } from "react";
import { listPending, REVIEW_CHANGED_EVENT } from "@/features/review/api";

/** Pending review proposals for the nav badge. Refetches when `key` changes (e.g. on navigation). Errors hide the badge. */
export function usePendingCount(key: string | null): { count: number | null; more: boolean } {
  const [state, setState] = useState<{ count: number | null; more: boolean }>({ count: null, more: false });
  useEffect(() => {
    let live = true;
    const load = () => listPending().then(
      (page) => { if (live) setState({ count: page.items.length, more: !!page.next_cursor }); },
      () => { if (live) setState({ count: null, more: false }); },
    );
    void load();
    // Approving or rejecting in the review queue updates the sidebar badge at once, not on the next page change.
    window.addEventListener(REVIEW_CHANGED_EVENT, load);
    return () => { live = false; window.removeEventListener(REVIEW_CHANGED_EVENT, load); };
  }, [key]);
  return state;
}
