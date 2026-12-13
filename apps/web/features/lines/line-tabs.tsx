"use client";
/**
 * LineTabs: the line's navigation on every line page (brief 143). Four tabs (Overview · Equipment · Work · Improve),
 * pills under the active one, and a grouped More menu with every other line page. Active state from the URL.
 */
import { usePathname } from "next/navigation";
import { SectionNav } from "@/components/ui/section-nav";
import { badgeText } from "@/features/machines/tabs";
import { useRole } from "@/features/roles";
import { usePersona } from "@/features/personas/persona-provider";
import { activeLineSection, lineMore, lineSections, type LineSectionKey, type LineSubKey } from "./tabs";

export function LineTabs({ lineId, counts }: { lineId: string; counts?: Partial<Record<LineSectionKey | LineSubKey, number | null>> }) {
  const active = activeLineSection(usePathname() ?? "", lineId);
  const { role } = useRole();
  const { admin } = usePersona();
  const view = { role, admin };
  const badges = Object.fromEntries(Object.entries(counts ?? {}).map(([k, n]) => [k, badgeText(n)]));
  return <SectionNav label="Line sections" sections={lineSections(lineId, view)} active={active} badges={badges} more={lineMore(lineId, view)} />;
}
