/** A project's health from facts, with the written reason beside it (brief 238). */
import { Badge } from "@/components/ui/primitives";
import { HEALTH_LABEL, HEALTH_TONE } from "@/features/projects/board-logic";
import type { Health } from "./rule";

export function HealthBadge({ value, reason = true }: { value: Health | undefined; reason?: boolean }) {
  if (!value?.health) return <span className="text-xs text-ink-faint">{value ? "Not judged" : ""}</span>;
  return (
    <span data-testid="health-badge" title={value.reason}>
      <Badge tone={HEALTH_TONE[value.health]}>{HEALTH_LABEL[value.health]}</Badge>
      {reason && value.health !== "on_track" && <span className="mt-0.5 block text-xs text-ink-muted">{value.reason}</span>}
    </span>
  );
}
