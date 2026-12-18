"use client";
/** What the palette's actions may do for this person: the page access matrix plus the plant's permission inventory (brief 255). */
import { useEffect, useMemo, useState } from "react";
import { usePathname } from "next/navigation";
import { getPermissions } from "@/features/permissions/api";
import { useTenant } from "@/features/tenants/tenant-provider";
import { useCanOpen } from "@/features/sidebar-prefs/access";
import type { ActionAccess } from "./registry";

/** Every action here writes something, so viewers get none. If the inventory cannot be read the page's own check still applies. */
export function useActionAccess(): ActionAccess {
  const { active } = useTenant();
  const canOpen = useCanOpen();
  const viewer = (active?.role as string | undefined) === "viewer";
  const [list, setList] = useState<string[] | null>(null);
  useEffect(() => {
    let live = true;
    getPermissions().then((p) => { if (live) setList(p.me.allowed); }, () => { if (live) setList(null); });
    return () => { live = false; };
  }, [active?.id]);
  return useMemo(() => ({
    canOpen: (key) => !viewer && canOpen(key),
    allowed: (perm) => !viewer && (list === null || list.includes(perm)),
  }), [viewer, canOpen, list]);
}

/** The ticket you are looking at, from the address (/tickets/<id>), or null. */
export function useTicketInContext(): string | null {
  const m = /^\/tickets\/([^/?#]+)\/?$/.exec(usePathname() ?? "");
  const id = m ? decodeURIComponent(m[1]) : null;
  return id && !["new", "board", "mine", "guest", "scan", "teams"].includes(id) ? id : null;
}
