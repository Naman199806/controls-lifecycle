"use client";
/** Proof of read-only (brief 243): every connection, its direction (always read) and what it reads, ready to send to the
 *  plant's IT. Copy it as text or print the page. Nothing here changes anything. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, PageHeader, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getProof } from "./api";
import { proofText } from "./logic";

export function ReadOnlyProof() {
  const { data, error } = useLoad(getProof, []);
  const [copied, setCopied] = useState(false);
  async function copy() {
    if (!data) return;
    try { await navigator.clipboard.writeText(proofText(data)); setCopied(true); } catch { setCopied(false); }
  }
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Data & setup" title="What we read from your plant"
        description="For your IT team: each connection, which way data moves, and exactly what is read."
        actions={data ? <>
          <Button size="sm" variant="secondary" onClick={copy}>{copied ? "Copied" : "Copy as text"}</Button>
          <Button size="sm" variant="secondary" onClick={() => window.print()}>Print</Button>
        </> : null} />
      {error ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={4} /> : (
        <>
          <Card className="px-4 py-3"><p className="text-sm font-medium text-ink" data-testid="read-only-statement">{data.statement}</p></Card>
          {!data.connections.length && <Card className="px-4 py-3 text-sm text-ink-muted">No connection is set up yet.</Card>}
          {data.connections.map((c) => (
            <Card key={c.connection_id} data-connection={c.connection_id} aria-label={`${c.line} ${c.kind}`}>
              <CardHeader title={`${c.plant} / ${c.line}`} subtitle={`${c.kind} at ${c.endpoint} (${c.status})`}
                actions={<Badge tone="success">Direction: {c.direction}</Badge>} />
              <div className="overflow-x-auto px-4 py-3">
                <p className="mb-2 text-sm text-ink">Reads {c.signals_read} value{c.signals_read === 1 ? "" : "s"}. Writes none.</p>
                {c.reads.length > 0 && (
                  <Table>
                    <thead><tr><Th>Address</Th><Th>Read as</Th><Th>Machine</Th></tr></thead>
                    <tbody>
                      {c.reads.map((r) => (
                        <tr key={r.address}><Td className="font-mono text-xs">{r.address}</Td><Td>{r.role.replace(/_/g, " ")}</Td><Td>{r.machine ?? "n/a"}</Td></tr>
                      ))}
                    </tbody>
                  </Table>
                )}
                {c.reads_truncated && <p className="mt-2 text-xs text-ink-muted">and {c.signals_read - c.reads.length} more</p>}
              </div>
            </Card>
          ))}
        </>
      )}
    </div>
  );
}
