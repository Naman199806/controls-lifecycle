"use client";
/**
 * The focus state for the shell and Home (brief 141). While loading, or if /focus cannot answer, `enabled` is null and
 * the shell keeps the usual sidebar, so a failed request never hides a menu item.
 */
import { usePersona } from "@/features/personas/persona-provider";
import { useLoad } from "@/features/plants/use-load";
import { useTenant } from "@/features/tenants/tenant-provider";
import { getFocus } from "./api";
import { focusLine, sidebarFor, type Sidebar } from "./items";
import type { FocusSetting } from "./types";

export interface FocusState {
  enabled: boolean | null;
  /** True until /focus answered or failed: the Home gate waits for it before redirecting anyone. */
  loading: boolean;
  setting: FocusSetting | null;
  /** The line the focus screens are about: the pilot line, else the person's home line. */
  lineId: string | null;
  sidebar: Sidebar;
  reload: () => void;
}

export function useFocus(): FocusState {
  const { active } = useTenant();
  const { persona, admin, homeLineId } = usePersona();
  const got = useLoad(() => getFocus(), [active?.id ?? null]);
  const setting = got.error == null ? got.data : null;
  const enabled = setting ? setting.enabled : null;
  const lineId = focusLine(setting?.pilot_line_id, homeLineId);
  return { enabled, loading: got.data == null && got.error == null, setting, lineId, sidebar: sidebarFor(enabled, persona, { admin, lineId }), reload: got.reload };
}
