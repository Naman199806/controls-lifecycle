"use client";
/** The finished handover (brief 259), read only: the sections the outgoing engineer kept, in the order the incoming lead
 *  reads them. One component for the page, for print and for the line-side TV (`big`: type from 48 px for 5 m). */
import { useEffect } from "react";
import { WATCH, type Section } from "./handover-draft";

/** Line-screen type, set inline: the design scale stops at text-2xl and the TV must read from 5 m. */
const T48 = { fontSize: "3rem", lineHeight: 1.15 } as const;
const T32 = { fontSize: "2rem", lineHeight: 1.2 } as const;
const T72 = { fontSize: "4.5rem", lineHeight: 1 } as const;

export function ComposedHandover({ sections, big = false }: { sections: Section[]; big?: boolean }) {
  if (sections.length === 0) return <p style={big ? T48 : undefined} className={big ? "text-white/80" : "text-sm text-ink-muted"}>Nothing to hand over.</p>;
  return (
    <div className={big ? "grid gap-8 lg:grid-cols-2" : "space-y-4"}>
      {sections.map((s) => (
        <section key={s.heading} aria-label={s.heading} className={big ? "break-inside-avoid rounded-2xl border-2 border-white/30 bg-white/5 p-8" : "break-inside-avoid"}>
          <h3 style={big ? T48 : undefined} className={big ? `font-bold ${s.heading === WATCH ? "text-white underline decoration-4 underline-offset-8" : "text-white/80"}` : "text-sm font-semibold text-ink"}>
            {s.heading === WATCH ? "★ " : ""}{s.heading}
          </h3>
          {s.items.length > 0 && (
            <ul style={big ? T48 : undefined} className={big ? "mt-4 space-y-4 text-white" : "mt-1 list-disc space-y-0.5 pl-5 text-sm text-ink"}>
              {s.items.map((i, n) => <li key={n}>{i}</li>)}
            </ul>
          )}
        </section>
      ))}
    </div>
  );
}

/** Full-screen view of the last handover for the line TV: same look as the line screen (dark, big type, no controls
 *  except the way out). Escape or the button leaves it. */
export function HandoverScreen({ title, subtitle, sections, onClose }: { title: string; subtitle: string; sections: Section[]; onClose: () => void }) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <div role="dialog" aria-modal="true" aria-label="Handover on the line screen" data-testid="handover-screen"
      className="fixed inset-0 z-50 overflow-auto bg-sidebar p-10 text-white print:hidden">
      <header className="mb-8 flex items-baseline justify-between gap-6">
        <div>
          <p style={T32} className="text-white/80">{subtitle}</p>
          <h2 style={T72} className="font-bold">{title}</h2>
        </div>
        <button type="button" onClick={onClose} style={{ fontSize: "1.75rem" }} className="rounded-xl border-2 border-white/40 px-6 py-3 font-semibold text-white hover:bg-white/10">Leave big screen</button>
      </header>
      <ComposedHandover sections={sections} big />
    </div>
  );
}
