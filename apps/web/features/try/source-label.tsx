import { Badge } from "@/components/ui/primitives";

/** "Sample data" vs "Your data": visible on every /try page so nobody mistakes one for the other. */
export function SourceLabel({ kind }: { kind: "sample" | "yours" | "choose" }) {
  if (kind === "choose") return <span data-testid="source-label"><Badge tone="neutral">Nothing loaded yet</Badge></span>;
  return kind === "sample"
    ? <span data-testid="source-label"><Badge tone="info">Sample data</Badge></span>
    : <span data-testid="source-label"><Badge tone="accent">Your data</Badge></span>;
}
