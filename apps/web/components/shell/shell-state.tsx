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
  collapsed: boolean;
  toggleCollapsed: () => void;
  drawerOpen: boolean;
  setDrawerOpen: (open: boolean) => void;
}

const Ctx = createContext<ShellState>({
  lastLine: null, rememberLine: () => {}, searchOpen: false, setSearchOpen: () => {},
  collapsed: false, toggleCollapsed: () => {}, drawerOpen: false, setDrawerOpen: () => {},
});

const COLLAPSE_KEY = "cl.sidebar-collapsed.v1";

export function ShellStateProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const userId = user?.id ?? null;
  const [lastLine, setLastLine] = useState<string | null>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Stored values are read after mount so the server render and the first client render agree.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reading browser storage after hydration
    setLastLine(readLastLine(userId));
    try { setCollapsed(window.localStorage.getItem(COLLAPSE_KEY) === "1"); } catch { /* blocked storage */ }
  }, [userId]);

  const rememberLine = useCallback((lineId: string) => {
    setLastLine((prev) => (prev === lineId ? prev : lineId));
    writeLastLine(lineId, userId);
  }, [userId]);

  const toggleCollapsed = useCallback(() => {
    setCollapsed((c) => {
      try { window.localStorage.setItem(COLLAPSE_KEY, c ? "0" : "1"); } catch { /* blocked storage */ }
      return !c;
    });
  }, []);

  // Ctrl+K / Cmd+K opens search from anywhere.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((o) => !o);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const value = useMemo(() => ({ lastLine, rememberLine, searchOpen, setSearchOpen, collapsed, toggleCollapsed, drawerOpen, setDrawerOpen }),
    [lastLine, rememberLine, searchOpen, collapsed, toggleCollapsed, drawerOpen]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useShell = () => useContext(Ctx);
