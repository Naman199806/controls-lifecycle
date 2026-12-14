"use client";
/** High-contrast and text-size toggles for the floor screens (brief 205). Kept on the device; applied only while on /floor. */
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { DEFAULT_DISPLAY, DISPLAY_KEY, nextSize, parseDisplay, SIZE_PCT, type Display } from "./display";

const Ctx = createContext<{ d: Display; toggleContrast(): void; cycleSize(): void } | null>(null);

export function DisplayProvider({ children }: { children: ReactNode }) {
  const [d, setD] = useState<Display>(DEFAULT_DISPLAY);
  // Saved choice is only known after mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { try { setD(parseDisplay(window.localStorage.getItem(DISPLAY_KEY))); } catch { /* default */ } }, []);
  useEffect(() => {
    const el = document.documentElement;
    el.style.fontSize = `${SIZE_PCT[d.size]}%`;
    return () => { el.style.fontSize = ""; };
  }, [d.size]);
  const save = useCallback((n: Display) => { setD(n); try { window.localStorage.setItem(DISPLAY_KEY, JSON.stringify(n)); } catch { /* not saved */ } }, []);
  return (
    <Ctx.Provider value={{ d, toggleContrast: () => save({ ...d, contrast: !d.contrast }), cycleSize: () => save({ ...d, size: nextSize(d.size) }) }}>
      <div data-floor-contrast={d.contrast ? "on" : "off"} data-floor-size={d.size}>
        <style>{`[data-floor-contrast="on"]{--color-canvas:#000;--color-surface:#000;--color-surface-sunken:#1a1a1a;--color-ink:#fff;--color-ink-muted:#f2f2f2;--color-line:#fff;--color-accent:#ffd400;--color-accent-strong:#ffe560;--color-accent-soft:#2b2500;--color-accent-ink:#000}`}</style>
        {children}
      </div>
    </Ctx.Provider>
  );
}

export function useDisplay() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useDisplay outside DisplayProvider");
  return v;
}
