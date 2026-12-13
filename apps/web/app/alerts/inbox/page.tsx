import { ErrorBoundary } from "@/components/ui/error-boundary";
import { InboxView } from "@/features/notifications/inbox-view";

export default function InboxPage() {
  return <ErrorBoundary><InboxView /></ErrorBoundary>;
}
