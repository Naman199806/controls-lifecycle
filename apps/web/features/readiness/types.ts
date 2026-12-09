/** Line readiness (brief 126). Mirrors ReadinessOut in services/api/src/api/routes/readiness.py. */
export interface ReadinessPart { key: string; label: string; weight: number; have: number; total: number; points: number }
export interface ReadinessFix {
  rank: number; kind: string; text: string; unlocks: number; points: number;
  machine_id: string | null; machine_name: string | null; href: string;
}
export interface ReadinessCapability { text: string; fix_kind: string | null }
export interface ReadinessMachine { machine_id: string; name: string; can: ReadinessCapability[]; cannot: ReadinessCapability[] }
export interface Readiness {
  line_id: string; line_name: string; score: number; parts: ReadinessPart[]; fixes: ReadinessFix[];
  fixes_total: number; machines: ReadinessMachine[];
}
