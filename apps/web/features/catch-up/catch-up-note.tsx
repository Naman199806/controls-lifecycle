"use client";
/** One line above the line's numbers while a collector is still sending what it kept (brief 363). Nothing otherwise,
 *  and nothing when the question cannot be answered: the page's own states say what went wrong. */
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n/use-locale";
import { getCatchUp } from "./api";
import { sentence, type CatchUp } from "./logic";

const EVERY_MS = 15_000;

export function CatchUpNote({ lineId }: { lineId: string }) {
  const { t, locale } = useT();
  const [got, setGot] = useState<CatchUp | null>(null);
  useEffect(() => {
    let live = true;
    const ask = () => {
      if (document.visibilityState === "hidden") return;
      getCatchUp(lineId).then((c) => { if (live) setGot(c); }, () => {});
    };
    ask();
    const timer = window.setInterval(ask, EVERY_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, [lineId]);
  const text = got ? sentence(got, t, locale) : null;
  if (!text) return null;
  return <p role="status" className="mb-3 rounded-md border border-accent bg-accent-soft px-3 py-2 text-sm text-ink">{text}</p>;
}
