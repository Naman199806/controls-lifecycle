import { ErrorBoundary } from "@/components/ui/error-boundary";
import { UploadView } from "@/features/ingest/upload-view";

export default function Page() {
  return (
    <ErrorBoundary>
      <UploadView />
    </ErrorBoundary>
  );
}
