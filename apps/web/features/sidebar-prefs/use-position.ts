"use client";
/**
 * My department and level from my 223 org position. Nothing without an API (the demo follows the Role control) or
 * without a position: the sidebar then follows the role.
 */
import { useEffect, useState } from "react";
import { getOrg } from "@/features/org/api";
import type { Level } from "@/features/org/types";
import { useTenant } from "@/features/tenants/tenant-provider";
import { useFrameData } from "@/components/shell/frame-data";
import { API_CONFIGURED } from "@/lib/api";

export interface Position { departmentId: string | null; departmentKey: string | null; level: Level | null }

const NONE: Position = { departmentId: null, departmentKey: null, level: null };

export function usePosition(): Position {
  const { active, userId } = useTenant();
  const who = `${active?.id ?? ""}:${userId ?? ""}`;
  const [state, setState] = useState<{ who: string; position: Position } | null>(null);
  const data = useFrameData();
  useEffect(() => {
    if (!API_CONFIGURED || !data) return;
    let live = true;
    getOrg().then((org) => {
      const seat = org.positions.find((p) => p.id === org.me.position_id);
      const dept = org.departments.find((d) => d.id === seat?.department_id);
      if (live && seat) setState({ who, position: { departmentId: dept?.id ?? null, departmentKey: dept?.key ?? null, level: seat.level } });
    }, () => { /* no org yet: follow the role */ });
    return () => { live = false; };
  }, [data, who]);
  return state && state.who === who ? state.position : NONE;
}
