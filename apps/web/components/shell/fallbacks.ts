/**
 * Brief 231: addresses the sidebar and breadcrumbs link to whose page is built by another brief (Me hub 232, My lines
 * 233, Plant 234). next.config.ts applies them as `fallback` rewrites: used only while no page matches, so each one
 * stops by itself the day its page lands. Delete them then.
 */
export const PAGE_FALLBACKS: { source: string; destination: string }[] = [
  { source: "/me", destination: "/me/scorecard" },
  { source: "/my-lines", destination: "/lines" },
  { source: "/plant", destination: "/plants" },
  { source: "/plant/:id", destination: "/plants/:id" },
];
