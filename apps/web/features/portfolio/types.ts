/** Portfolio shapes (brief 301). Written by hand until the route is in the generated contract (see the PR's integration notes). */
export type Mark = { kind: string; reason: string };
export type Loss = { label: string; minutes: number };
export type Freshness = "fresh" | "stale" | "none";

export type PortfolioLine = {
  plant_id: string; plant_name: string; line_id: string; line_name: string; sample: boolean; comparable: boolean;
  rank: number | null; marks: Mark[]; oee: number | null; trend: (number | null)[]; change_points: number | null;
  top_loss: Loss | null; critical_open: number; freshness: Freshness; last_data_at: string | null; definition_id: string;
};

export type PortfolioPlant = {
  plant_id: string; plant_name: string; lines: number; ranked_lines: number; rank: number | null; marks: Mark[];
  oee: number | null; trend: (number | null)[]; change_points: number | null; top_loss: Loss | null;
  critical_open: number; freshness: Freshness; last_data_at: string | null;
};

export type Portfolio = {
  weeks: 4 | 13; week: string | null; definition_id: string; scope: "company" | "plants"; plant_id: string | null;
  sample: boolean; plants: PortfolioPlant[]; lines: PortfolioLine[]; truncated: boolean;
};

/** The filters that live in the address: `weeks`, `plant`, `show`. */
export type Filters = { weeks: 4 | 13; plant: string | null; show: "all" | "compared" };
