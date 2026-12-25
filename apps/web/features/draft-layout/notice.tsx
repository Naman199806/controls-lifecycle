"use client";
/** Brief 343: "Draft: not to scale" wherever a line's drawing is shown, until a person confirms sizes and places. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { CHANGED, getDraft } from "./api";

/** `view` says which drawing the screen shows: the published one (maps) or the newest (the editor). */
export function DraftNotice({ lineId, view = "published", link = true }: { lineId: string; view?: "published" | "newest"; link?: boolean }) {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    let live = true;
    const read = () => getDraft(lineId, false).then(
      (s) => { if (live) setShown(view === "newest" ? s.newest_not_to_scale : s.published_not_to_scale); },
      () => {},                                   // no answer (offline floor screen): keep what was last said
    );
    void read();
    window.addEventListener(CHANGED, read);
    return () => { live = false; window.removeEventListener(CHANGED, read); };
  }, [lineId, view]);
  if (!shown) return null;
  return (
    <p data-draft-notice role="note" className="mb-3 rounded-md border border-line-strong bg-accent-soft px-3 py-2 text-sm text-ink">
      <strong>Draft: not to scale.</strong> Sizes and places are not confirmed, so do not measure or walk by this drawing.
      {link && <> <Link className="underline" href={`/lines/${encodeURIComponent(lineId)}/draft-layout`}>Check sizes and places</Link></>}
    </p>
  );
}
