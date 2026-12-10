import { ErrorBoundary } from "@/components/ui/error-boundary";
import { DerivedStopsView } from "@/features/derived-stops/review-view";

export default function StopsFromWorkOrdersPage() {
  return <ErrorBoundary><DerivedStopsView /></ErrorBoundary>;
}
