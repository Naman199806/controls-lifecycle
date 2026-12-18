/** Shapes of GET /me/wins (brief 264). Kept next to the client until contracts/openapi.json is regenerated with the route. */
export interface Win { key: "tickets" | "pm" | "rounds" | "fixes"; label: string; count: number; href: string | null }
export interface RecoveredProject { title: string; href: string; minutes_per_month: number }
export interface Wins {
  week: string;
  start: string;
  end: string;
  items: Win[];
  recovered_minutes_per_month: number | null;
  recovered_projects: RecoveredProject[];
  /** How the recovered minutes were measured (the 262 explanation is linked from the card). */
  explain: string;
  sentence: string;
  personal: boolean;
}
