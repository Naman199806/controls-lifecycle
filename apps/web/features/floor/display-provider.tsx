"use client";
/** Sunlight theme, glove mode and text-size toggles for the floor screens (briefs 205, 251). Kept on the device; applied only while on /floor. */
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { markGloveChosen } from "../floor-mode/device";
import { DEFAULT_DISPLAY, DISPLAY_KEY, nextSize, parseDisplay, SIZE_PCT, wantsSunlight, type Display } from "./display";

interface Api { d: Display; sunlight: boolean; toggleContrast(): void; cycleSize(): void; toggleGlove(): void; toggleAuto(): void }
const Ctx = createContext<Api | null>(null);

interface LightSensor extends EventTarget { illuminance: number; start(): void; stop(): void }
declare global { interface Window { AmbientLightSensor?: new (o?: { frequency: number }) => LightSensor } }

export function DisplayProvider({ children }: { children: ReactNode }) {
  const [d, setD] = useState<Display>(DEFAULT_DISPLAY);
  const [lux, setLux] = useState<number | null>(null);
  // Saved choice is only known after mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { try { setD(parseDisplay(window.localStorage.getItem(DISPLAY_KEY))); } catch { /* default */ } }, []);
  useEffect(() => {
    const el = document.documentElement;
    el.style.fontSize = `${SIZE_PCT[d.size]}%`;
    return () => { el.style.fontSize = ""; };
  }, [d.size]);
  // Follow the light sensor where the browser allows it; otherwise the one-tap switch is all there is.
  useEffect(() => {
    if (!d.auto || typeof window === "undefined" || !window.AmbientLightSensor) return;
    let s: LightSensor | null = null;
    try {
      s = new window.AmbientLightSensor({ frequency: 0.2 });
      const read = () => setLux(s?.illuminance ?? null);
      s.addEventListener("reading", read);
      s.start();
      return () => { s?.removeEventListener("reading", read); s?.stop(); };
    } catch { return; }
  }, [d.auto]);
  const save = useCallback((n: Display) => { setD(n); try { window.localStorage.setItem(DISPLAY_KEY, JSON.stringify(n)); } catch { /* not saved */ } }, []);
  const sunlight = d.contrast || (d.auto && wantsSunlight(lux));
  return (
    <Ctx.Provider value={{ d, sunlight, toggleContrast: () => save({ ...d, contrast: !d.contrast }), cycleSize: () => save({ ...d, size: nextSize(d.size) }),
      toggleGlove: () => { markGloveChosen(); save({ ...d, glove: !d.glove }); }, toggleAuto: () => save({ ...d, auto: !d.auto }) }}>
      <div data-floor-contrast={sunlight ? "on" : "off"} data-floor-glove={d.glove ? "on" : "off"} data-floor-size={d.size}>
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
