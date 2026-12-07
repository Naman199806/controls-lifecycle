import { Badge } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { DEMO_SOURCE_LABEL } from "./lifecycle";

/** Lifecycle status comes from the demo table in mock mode only (see ./lifecycle.ts). */
export const DEMO_LIFECYCLE = !API_CONFIGURED;

/** Trust label for where the lifecycle statuses on a screen come from. */
export function LifecycleSourceNote() {
  return DEMO_LIFECYCLE
    ? <Badge tone="info">{DEMO_SOURCE_LABEL}</Badge>
    : <span className="text-xs text-ink-muted">Lifecycle status shows Unknown until lifecycle records are linked to devices.</span>;
}
