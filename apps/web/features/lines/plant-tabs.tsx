"use client";
/** PlantTabs (brief 104): the plant hub's sections on every plant page: Overview · Roadmap · Sharing · Add data. */
import { usePathname } from "next/navigation";
import { SectionNav } from "@/components/ui/section-nav";
import { activePlantSection, plantSections } from "./tabs";

export function PlantTabs({ plantId }: { plantId: string }) {
  const active = activePlantSection(usePathname() ?? "", plantId);
  return <SectionNav label="Plant sections" sections={plantSections(plantId)} active={active} />;
}
