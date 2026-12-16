import type { NavIcon } from "./nav-items";

/* 16px stroke icons, drawn for this app (no icon font, no external set). */
const PATHS: Record<NavIcon | "menu" | "close" | "chevron" | "collapse" | "expand" | "lock", string> = {
  lock: "M4 7h8v6.5H4zM5.5 7V5a2.5 2.5 0 0 1 5 0v2",
  lines: "M2 5h12M2 11h12M4.5 3.5v3M8 3.5v3M11.5 3.5v3M4.5 9.5v3M8 9.5v3M11.5 9.5v3",
  incidents: "M8 2.5 14 13H2zM8 6.5v3M8 11.25v.25",
  search: "M7 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM14 14l-3.5-3.5",
  sourcing: "M2.5 3h1.75l1.5 7.5h7l1.25-5.5H5M6.5 13a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5zM11.5 13a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5z",
  fixtures: "M3 3h4v4H3zM9 9h4v4H9zM7 5h3.5a1.5 1.5 0 0 1 1.5 1.5V9M5 7v3.5A1.5 1.5 0 0 0 6.5 12H9",
  more: "M3.5 8h.01M8 8h.01M12.5 8h.01",
  collapse: "M10 4 6 8l4 4M2.5 2.5v11",
  expand: "M6 4l4 4-4 4M13.5 2.5v11",
  home: "M3 7.5 8 3l5 4.5V13H9.5V9.5h-3V13H3z",
  plants: "M2 13.5h12M3 13.5V6l3 2V6l3 2V6l3 2v5.5M11 3.5h2v3",
  devices: "M3 2.5h10v11H3zM3 6h10M3 9.5h10M5.5 4.25h1M5.5 7.75h1M5.5 11.25h1",
  review: "M3 2.5h10v8H8.5L5.5 13v-2.5H3zM5.5 6.5l1.5 1.5 3-3",
  capture: "M2.5 5h2l1-1.5h5l1 1.5h2v7.5h-11zM8 11a2.25 2.25 0 1 0 0-4.5A2.25 2.25 0 0 0 8 11z",
  upload: "M8 10.5V3M5 6l3-3 3 3M3 10.5v2.5h10v-2.5",
  walkdown: "M3 13.5h10M5 13.5V5.5l3-2.5 3 2.5v8M7 8.5h2M7 11h2",
  workorders: "M4 2.5h6l2.5 2.5v8.5h-8.5zM9.5 2.5V5H12M6 8h4M6 10.5h4",
  alerts: "M8 2.5a3.5 3.5 0 0 0-3.5 3.5v2.5L3 11h10l-1.5-2.5V6A3.5 3.5 0 0 0 8 2.5zM6.5 13a1.5 1.5 0 0 0 3 0",
  spares: "M2.5 13.5h11M3.5 13.5v-9h9v9M3.5 9h9M6 6.5h1.5M6 11h1.5M9 11h1.5",
  settings: "M3 4.5h6M12 4.5h1M3 8h1M7 8h6M3 11.5h5M11 11.5h2M10.5 3v3M5.5 6.5v3M9.5 10v3",
  menu: "M2.5 4.5h11M2.5 8h11M2.5 11.5h11",
  close: "M4 4l8 8M12 4l-8 8",
  chevron: "M5 10l3-3 3 3",
  work: "M2.5 5h11v8h-11zM6 5V3.5h4V5M2.5 8.5h11M7 8.5v1.5h2V8.5",
  reports: "M3.5 2.5h9v11h-9zM5.5 10.5v-2M8 10.5v-4M10.5 10.5V9",
  // brief 162: one per module and section
  machines: "M2.5 6h11v6.5h-11zM4.5 6V3.5h3V6M5 9.25h1.5M9.5 9.25a.75.75 0 1 0 1.5 0 .75.75 0 0 0-1.5 0",
  floor: "M2.5 13.5h11M2.5 13.5V8l3-2v2l3-2v2l3-2v7.5M11.5 3v3",
  hmi: "M2.5 3h11v8h-11zM6 13.5h4M8 11v2.5M4.5 5.5h3M4.5 8h2M10 7a1 1 0 1 0 0-.01",
  voice: "M8 2.5a1.75 1.75 0 0 0-1.75 1.75v3.5a1.75 1.75 0 0 0 3.5 0v-3.5A1.75 1.75 0 0 0 8 2.5zM4.5 7.5a3.5 3.5 0 0 0 7 0M8 11v2.5",
  usecases: "M3 3h4v4H3zM9 3h4v4H9zM3 9h4v4H3zM9 11h4M11 9v4",
  roi: "M2.5 13.5h11M3.5 11l3-3 2 2 4-4.5M10 5.5h2.5V8",
  installed: "M2.5 4.5 8 2l5.5 2.5v7L8 14l-5.5-2.5zM2.5 4.5 8 7l5.5-2.5M8 7v7",
  migrate: "M2.5 5h8.5M8.5 2.5 11 5 8.5 7.5M13.5 11H5M7.5 8.5 5 11l2.5 2.5",
  admin: "M8 2.5 13 4.5v3.5c0 3-2.25 5-5 5.5-2.75-.5-5-2.5-5-5.5V4.5zM6 8l1.5 1.5L10.5 6.5",
  book: "M3 3.5h4.25c.5 0 .75.25.75.75V13c0-.5-.25-.75-.75-.75H3zM13 3.5H8.75c-.5 0-.75.25-.75.75V13c0-.5.25-.75.75-.75H13z",
  itreview: "M3.5 2.5h9v11h-9zM5.5 5.5h5M5.5 8h3M9 11l1.25 1.25L12.5 10",
  maintenance: "M10.5 2.75a3 3 0 0 0-3.9 3.9L2.75 10.5a1.25 1.25 0 0 0 1.75 1.75L8.35 8.4a3 3 0 0 0 3.9-3.9l-1.75 1.75-1.5-.25-.25-1.5z",
  improve: "M2.5 12.5 6 9l2.5 2.5 5-5.5M10 6h3.5v3.5",
  data: "M8 2.5c3 0 5.5.9 5.5 2s-2.5 2-5.5 2-5.5-.9-5.5-2 2.5-2 5.5-2zM2.5 4.5v7c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2v-7M2.5 8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2",
};

export function Icon({ name, className = "size-4" }: { name: keyof typeof PATHS; className?: string }) {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth={1.4} strokeLinecap="round" strokeLinejoin="round"
      aria-hidden className={className}>
      <path d={PATHS[name]} />
    </svg>
  );
}
