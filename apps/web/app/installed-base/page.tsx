import { ErrorBoundary } from "@/components/ui/error-boundary";
import { InstalledBaseView } from "@/features/installed-base/installed-base-view";

export default function Page() {
  return (
    <ErrorBoundary>
      <InstalledBaseView />
    </ErrorBoundary>
  );
}
