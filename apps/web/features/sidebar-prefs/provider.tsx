"use client";
/**
 * Brief 221: the signed-in person's sidebar, shared by the desktop sidebar, the phone drawer and the Customize panel.
 * Loads once per tenant and person; edits show at once and are saved in the order they were made.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { listPlants } from "@/features/plants/api";
import { useRole } from "@/features/roles";
import { useTenant } from "@/features/tenants/tenant-provider";
import { useFrameData } from "@/components/shell/frame-data";
import { useCanOpen } from "./access";
import { getSidebar, saveSidebar, type MySidebar, type PlantSidebar } from "./api";
import { compose, type Ctx, type Prefs, type View } from "./logic";
import { usePosition, type Position } from "./use-position";

interface SidebarState {
  ready: boolean;
  view: View;
  ctx: Ctx;
  /** My 223 org position (all null without one). */
  position: Position;
  userId: string | null;
  /** Saved in this browser only (demo, or the server could not answer). */
  sample: boolean;
  /** The plant whose defaults and locks apply to me. */
  plantId: string | null;
  error: string | null;
  panelOpen: boolean;
  setPanelOpen: (open: boolean) => void;
  /** Save new pins; null resets to the role's default. */
  save: (prefs: Prefs | null) => void;
  /** An admin saved a plant's defaults: apply them when it is my plant. */
  plantSaved: (plant: PlantSidebar) => void;
}

const firstPlant = async () => (await listPlants())[0]?.id ?? null;

const Context = createContext<SidebarState | null>(null);

export function SidebarPrefsProvider({ children }: { children: ReactNode }) {
  const { active, userId } = useTenant();
  const { admin } = usePersona();
  const { role } = useRole();
  const can = useCanOpen();
  const position = usePosition();
  const who = `${active?.id ?? ""}:${userId ?? ""}`;
  const [state, setState] = useState<{ who: string; data: MySidebar } | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const queue = useRef<Promise<void>>(Promise.resolve());

  const asks = useFrameData();
  useEffect(() => {
    if (!asks) return;
    let live = true;
    getSidebar(userId, firstPlant).then((data) => { if (live) setState({ who, data }); });
    return () => { live = false; };
  }, [asks, who, userId]);

  const data = state && state.who === who ? state.data : null;
  const matrixRole = role === "line-owner" ? "line_owner" : role;
  const ctx = useMemo<Ctx>(() => ({
    role, admin, roleDefault: (matrixRole && data?.defaults[matrixRole]) || null, locked: data?.locked ?? [],
    department: position.departmentKey, can,
  }), [role, admin, matrixRole, data, position, can]);
  const view = useMemo(() => compose(data?.prefs ?? null, ctx), [data, ctx]);

  const save = useCallback((prefs: Prefs | null) => {
    if (!data) return;
    setState({ who, data: { ...data, prefs } });
    setError(null);
    queue.current = queue.current.then(() => saveSidebar(userId, prefs, data.sample))
      .catch(() => setError("Could not save your sidebar. It will be as before after a reload."));
  }, [data, who, userId]);

  const plantSaved = useCallback((plant: PlantSidebar) => {
    setState((s) => (s && s.data.plant_id === plant.plant_id ? { ...s, data: { ...s.data, ...plant } } : s));
  }, []);

  const value = useMemo<SidebarState>(() => ({
    ready: !!data && role !== null, view, ctx, position, userId, sample: data?.sample ?? false, plantId: data?.plant_id ?? null, error,
    panelOpen, setPanelOpen, save, plantSaved,
  }), [data, role, view, ctx, position, userId, error, panelOpen, save, plantSaved]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useSidebar(): SidebarState {
  const v = useContext(Context);
  if (!v) throw new Error("useSidebar outside SidebarPrefsProvider");
  return v;
}
