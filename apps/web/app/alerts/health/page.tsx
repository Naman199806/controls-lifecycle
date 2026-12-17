import { ErrorBoundary } from "@/components/ui/error-boundary";
import { HealthView } from "@/features/alerts/health-view";

/** /alerts/health: alert health per line and plant (brief 240). */
export default function AlertHealthPage() {
  return <ErrorBoundary><HealthView /></ErrorBoundary>;
}
