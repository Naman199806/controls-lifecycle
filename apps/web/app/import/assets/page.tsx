import { ErrorBoundary } from "@/components/ui/error-boundary";
import { AssetImportView } from "@/features/assets/import-view";

export default function AssetImportPage() {
  return (
    <ErrorBoundary>
      <AssetImportView />
    </ErrorBoundary>
  );
}
