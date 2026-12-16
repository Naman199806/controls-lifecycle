"use client";
/** The hub tab row (brief 234): real addresses (`?tab=`), only the tabs this person may open. */
import { useSearchParams } from "next/navigation";
import { SectionNav } from "@/components/ui/section-nav";
import { canOpen } from "./access";
import { pickTab, visibleTabs, type TabDef } from "./logic";

export function useHubTab(all: readonly TabDef[], base: string) {
  const query = useSearchParams();
  const tabs = visibleTabs(all, canOpen);
  const active = pickTab(tabs, query.get("tab"));
  const plant = query.get("plant");
  const href = (key: string) => {
    const q = [key === tabs[0]?.key ? "" : `tab=${key}`, plant ? `plant=${encodeURIComponent(plant)}` : ""].filter(Boolean).join("&");
    return q ? `${base}?${q}` : base;
  };
  const bar = (label: string) => (
    <SectionNav label={label} active={{ section: active, sub: null }}
      sections={tabs.map((t) => ({ key: t.key, label: t.label, href: href(t.key), subs: [] }))} />
  );
  return { active, bar, plant };
}
