"use client";
/**
 * Shell state shared by the sidebar, context bar, phone bar and search: the remembered last line (so Lines
 * opens straight to it), whether the command palette is open, and the collapsed sidebar. Stored values
 * live in localStorage behind try/catch (see ./context).
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useAuth } from "@/lib/auth/auth-provider";
import { readLastLine, writeLastLine } from "./context";

interface ShellState {
  lastLine: string | null;
  rememberLine: (lineId: string) => void;
  searchOpen: boolean;
  setSearchOpen: (open: boolean) => void;
  /** Open search with this text already typed (the sidebar's Go to… hands its query over). */
  openSearch: (seed?: string) => void;
  searchSeed: string;
  collapsed: boolean;
  toggleCollapsed: () => void;
  /** A page that needs the width starts the sidebar folded, unless the person opened it themselves (brief 350). */
  setCompact: (on: boolean) => void;
  drawerOpen: boolean;
  setDrawerOpen: (open: boolean) => void;
}

const Ctx = createContext<ShellState>({
  lastLine: null, rememberLine: () => {}, searchOpen: false, setSearchOpen: () => {}, openSearch: () => {}, searchSeed: "",
  collapsed: false, toggleCollapsed: () => {}, setCompact: () => {}, drawerOpen: false, setDrawerOpen: () => {},
});

const COLLAPSE_KEY = "cl.sidebar-collapsed.v1";

export function ShellStateProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const userId = user?.id ?? null;
  const [lastLine, setLastLine] = useState<string | null>(null);
  const [searchOpen, setSearchOpenRaw] = useState(false);
  const [searchSeed, setSearchSeed] = useState("");
  const setSearchOpen = useCallback((open: boolean) => { setSearchOpenRaw(open); if (!open) setSearchSeed(""); }, []);
  const openSearch = useCallback((seed = "") => { setSearchSeed(seed); setSearchOpenRaw(true); }, []);
  const [stored, setStored] = useState<string | null>(null);   // "1" folded, "0" opened by the person, null never said
  const [compact, setCompact] = useState(false);
  const collapsed = stored === "1" || (compact && stored !== "0");
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Stored values are read after mount so the server render and the first client render agree.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reading browser storage after hydration
    setLastLine(readLastLine(userId));
    try { setStored(window.localStorage.getItem(COLLAPSE_KEY)); } catch { /* blocked storage */ }
  }, [userId]);

  const rememberLine = useCallback((lineId: string) => {
    setLastLine((prev) => (prev === lineId ? prev : lineId));
    writeLastLine(lineId, userId);
  }, [userId]);

  const toggleCollapsed = useCallback(() => {
    const next = collapsed ? "0" : "1";
    try { window.localStorage.setItem(COLLAPSE_KEY, next); } catch { /* blocked storage */ }
    setStored(next);
  }, [collapsed]);

  // Ctrl+K / Cmd+K opens search from anywhere.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchSeed("");
        setSearchOpenRaw((o) => !o);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const value = useMemo(() => ({ lastLine, rememberLine, searchOpen, setSearchOpen, openSearch, searchSeed, collapsed, toggleCollapsed, setCompact, drawerOpen, setDrawerOpen }),
    [lastLine, rememberLine, searchOpen, setSearchOpen, openSearch, searchSeed, collapsed, toggleCollapsed, drawerOpen]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useShell = () => useContext(Ctx);
