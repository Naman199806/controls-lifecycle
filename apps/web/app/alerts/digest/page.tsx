import { ErrorBoundary } from "@/components/ui/error-boundary";
import { DigestView } from "@/features/notifications/digest-view";

export default function DigestPage() {
  return <ErrorBoundary><DigestView /></ErrorBoundary>;
}
