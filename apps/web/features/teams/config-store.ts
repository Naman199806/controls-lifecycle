"use client";
/**
 * Where the plant's teams, routing rules, machine owners and settings live in the browser demo (brief 200). The API tables
 * exist (db/migrations/0200) and the routes are wired by the lead, so until then this is kept in localStorage behind one
 * external-store hook. Offline demo starts with a synthetic plant; with the API configured it starts with the six default
 * teams, the default rules and nobody on them, for an admin to fill in.
 */
import { useCallback, useMemo, useSyncExternalStore } from "react";
import { API_CONFIGURED } from "@/lib/api";
import { DEFAULT_RULES, DEFAULT_SETTINGS, DEFAULT_SHIFTS, defaultTeams } from "../action-routing/rules";
import type { RoutingConfig } from "../action-routing/types";
import { PEOPLE } from "../tickets/seed";
import { demoConfig } from "./seed";
import { SERVER_MODE } from "../tickets/server-store";
import { useServerRoutingConfig } from "./server-teams";

const KEY = "racklore.teams.config.v1";
const listeners = new Set<() => void>();
let seeded: string | null = null;
let memory: string | null = null;

const blank = (): RoutingConfig => ({
  teams: defaultTeams(), people: PEOPLE, rules: DEFAULT_RULES.map((r) => ({ ...r })), owners: [], shifts: DEFAULT_SHIFTS.map((s) => ({ ...s })),
  settings: { ...DEFAULT_SETTINGS, channels: { ...DEFAULT_SETTINGS.channels } }, unavailable: [], line_owners: {},
});

function raw(): string {
  if (memory !== null) return memory;
  try { const v = window.localStorage.getItem(KEY); if (v) return v; } catch { /* private mode */ }
  if (seeded === null) seeded = JSON.stringify(API_CONFIGURED ? blank() : demoConfig());
  return seeded;
}

/** Read what is stored, fixing anything missing so a half-written config never breaks routing. */
export function parseConfig(text: string): RoutingConfig {
  const base = blank();
  try {
    const v = JSON.parse(text) as Partial<RoutingConfig>;
    return {
      teams: Array.isArray(v.teams) && v.teams.length ? v.teams : base.teams,
      people: PEOPLE,
      rules: Array.isArray(v.rules) ? v.rules : base.rules,
      owners: Array.isArray(v.owners) ? v.owners : [],
      shifts: Array.isArray(v.shifts) && v.shifts.length ? v.shifts : base.shifts,
      settings: { ...base.settings, ...(v.settings ?? {}), channels: { ...base.settings.channels, ...(v.settings?.channels ?? {}) } },
      unavailable: Array.isArray(v.unavailable) ? v.unavailable : [],
      line_owners: v.line_owners && typeof v.line_owners === "object" ? v.line_owners : {},
    };
  } catch { return base; }
}

/** The config right now, outside React (the tickets store routes new tickets with it). */
export const loadRoutingConfig = (): RoutingConfig => parseConfig(raw());

function save(c: RoutingConfig) {
  const text = JSON.stringify(c);
  try { window.localStorage.setItem(KEY, text); memory = null; } catch { memory = text; }
  listeners.forEach((f) => f());
}
const subscribe = (cb: () => void) => { listeners.add(cb); window.addEventListener("storage", cb); return () => { listeners.delete(cb); window.removeEventListener("storage", cb); }; };

/** The routing config and a way to change it (admins and leads; the UI decides who sees the controls). */
export function useRoutingConfig(): { cfg: RoutingConfig; ready: boolean; update: (fn: (c: RoutingConfig) => RoutingConfig) => void; error?: string } {
  // SERVER_MODE is fixed for the page load, so the same hooks run every render. Signed in, the setup is the plant's, on the server.
  // eslint-disable-next-line react-hooks/rules-of-hooks
  if (SERVER_MODE) return useServerRoutingConfig(blank);
  // eslint-disable-next-line react-hooks/rules-of-hooks
  return useLocalRoutingConfig();
}

function useLocalRoutingConfig(): { cfg: RoutingConfig; ready: boolean; update: (fn: (c: RoutingConfig) => RoutingConfig) => void } {
  const text = useSyncExternalStore(subscribe, raw, () => "");
  const update = useCallback((fn: (c: RoutingConfig) => RoutingConfig) => save(fn(loadRoutingConfig())), []);
  const cfg = useMemo(() => (text ? parseConfig(text) : blank()), [text]);
  return { cfg, ready: text !== "", update };
}
