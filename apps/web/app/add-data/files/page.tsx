import { ErrorBoundary } from "@/components/ui/error-boundary";
import { AddFilesView } from "@/features/add-files/add-files-view";

export default function AddFilesPage() {
  return (
    <ErrorBoundary>
      <AddFilesView />
    </ErrorBoundary>
  );
}
