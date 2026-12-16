/**
 * Brief 231: the duplicates, merged. Each pair is one page with two tabs; both keep their address, so old links and
 * bookmarks open the right tab. The shell draws the tabs (page-tabs.tsx), so neither page knows about the other.
 */
export interface MergedTab { label: string; href: string; current: boolean; badge?: "review" }
export interface Merged { name: string; tabs: MergedTab[] }

export function mergedTabs(pathname: string | null | undefined, lineId: string | null): Merged | null {
  const path = (pathname ?? "").split(/[?#]/)[0].replace(/\/+$/, "");
  const line = /^\/lines\/([^/]+)\/review$/.exec(path)?.[1];
  if (line || path === "/review") {
    const at = line ?? (lineId ? encodeURIComponent(lineId) : null);
    return { name: "Weekly review", tabs: [
      { label: "Weekly review", href: at ? `/lines/${at}/review` : "/lines", current: !!line },
      { label: "Review", href: "/review", current: !line, badge: "review" },
    ] };
  }
  if (path === "/add-data" || path === "/upload") {
    return { name: "Connect data", tabs: [
      { label: "Connect data", href: "/add-data", current: path === "/add-data" },
      { label: "Uploads", href: "/upload", current: path === "/upload" },
    ] };
  }
  return null;
}
