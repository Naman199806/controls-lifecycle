/**
 * Where a page lives in the plant (brief 104): Plant › Line › Machine, or an app-wide area (Incidents, Spares, ...).
 * Strict rule: anything about one machine lives under that machine, anything about a line under the line, anything
 * plant-wide under the plant. Pure and unit-tested: every route in app/ maps to exactly one place.
 */
import { activeItem } from "../../components/shell/nav-items";
import { activeMachineSection } from "../machines/tabs";
import { activeLineSection, activePlantSection } from "./tabs";

export type Place =
  | { level: "plant"; id: string; section: string; sub: null }
  | { level: "line"; id: string; section: string; sub: string | null }
  | { level: "machine"; id: string; section: string; sub: string | null }
  | { level: "app"; area: string };

const dec = (s: string) => { try { return decodeURIComponent(s); } catch { return s; } };

/** The one place a URL belongs to, or null for chrome-free pages (sign-in, onboarding, the OEM portal). */
export function placeOf(url: string): Place | null {
  const [path, query = ""] = url.split("?");
  const seg = path.split("#")[0].split("/").filter(Boolean);
  const [a, b, c] = seg;
  const machine = (id: string) => {
    const hit = activeMachineSection(url, id);
    return hit ? { level: "machine" as const, id, section: hit.section, sub: hit.sub } : null;
  };
  if (a === "plants" && b) {
    const hit = activePlantSection(path, dec(b));
    return hit ? { level: "plant", id: dec(b), section: hit.section, sub: null } : null;
  }
  if (a === "lines" && b) {
    const hit = activeLineSection(path, dec(b));
    return hit ? { level: "line", id: dec(b), section: hit.section, sub: hit.sub } : null;
  }
  if (a === "machines" && b) return machine(dec(b));
  if (a === "hmi" && b === "setup" && c) return machine(dec(c));
  if (a === "hmi" && b && b !== "setup") return machine(dec(b));
  const q = new URLSearchParams(query).get("machine");
  if (q && (path === "/cad" || path === "/sourcing/new")) return machine(q);
  if (path === "/me") return { level: "app", area: "Me" };
  if (a === "my-lines") return { level: "app", area: "My lines" };   // brief 233
  if (a === "plant") return { level: "app", area: "Plant" };         // brief 234: the plant hub
  const item = activeItem(path);
  return item ? { level: "app", area: item.label } : null;
}
