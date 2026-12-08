"use client";
/**
 * LineTabs: the line hub's navigation on every line page (brief 103). Five sections (Overview · Run ·
 * Improve · Maintain · Plan) and, under the active one, its pages as pills. Active state from the URL.
 */
import { usePathname } from "next/navigation";
import { SectionNav } from "@/components/ui/section-nav";
import { badgeText } from "@/features/machines/tabs";
import { activeLineSection, lineSections, type LineSectionKey, type LineSubKey } from "./tabs";

export function LineTabs({ lineId, counts }: { lineId: string; counts?: Partial<Record<LineSectionKey | LineSubKey, number | null>> }) {
  const active = activeLineSection(usePathname() ?? "", lineId);
  const badges = Object.fromEntries(Object.entries(counts ?? {}).map(([k, n]) => [k, badgeText(n)]));
  return <SectionNav label="Line sections" sections={lineSections(lineId)} active={active} badges={badges} />;
}
