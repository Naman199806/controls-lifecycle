import { ErrorBoundary } from "@/components/ui/error-boundary";
import { CaptureView } from "@/features/capture/capture-view";

export default function Page() {
  return (
    <ErrorBoundary>
      <CaptureView />
    </ErrorBoundary>
  );
}
