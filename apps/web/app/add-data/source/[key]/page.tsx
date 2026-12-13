import { notFound } from "next/navigation";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { HistoryView } from "@/features/ingest/history-view";
import { isSourceKey, SOURCE_KEYS } from "@/features/ingest/hub-logic";

export function generateStaticParams() {
  return SOURCE_KEYS.map((key) => ({ key }));
}

export default async function SourceHistoryPage({ params }: { params: Promise<{ key: string }> }) {
  const { key } = await params;
  if (!isSourceKey(key)) notFound();
  return (
    <ErrorBoundary>
      <HistoryView source={key} />
    </ErrorBoundary>
  );
}
