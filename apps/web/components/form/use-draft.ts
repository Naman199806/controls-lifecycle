"use client";
import { useEffect, useState } from "react";
import { clearDraft, loadDraft, restoreText, saveDraft, type Draft } from "./logic";

/** Autosaves long text locally (debounced). `offer` is the "Restore your draft from 10:42?" prompt, if any. */
export function useDraft(id: string, value: string, setValue: (v: string) => void) {
  const [offer, setOffer] = useState<Draft | null>(null);
  // Reads browser storage once per id after mount (not during render, so server and client markup match).
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    try { setOffer(loadDraft(window.localStorage, id, value)); } catch { /* storage blocked */ }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  useEffect(() => {
    if (offer) return; // do not overwrite the draft before the person decides
    const t = setTimeout(() => { try { saveDraft(window.localStorage, id, value); } catch { /* ignore */ } }, 600);
    return () => clearTimeout(t);
  }, [id, value, offer]);
  return {
    offerText: offer ? restoreText(offer) : null,
    restore: () => { if (offer) setValue(offer.value); setOffer(null); },
    discard: () => { try { clearDraft(window.localStorage, id); } catch { /* ignore */ } setOffer(null); },
    clear: () => { try { clearDraft(window.localStorage, id); } catch { /* ignore */ } },
  };
}
