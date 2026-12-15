"use client";
/** "Changed: ..." notices and the "read and understood" acknowledgements for the person looking (brief 202). */
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { book } from "./api";
import { enc, errText, useActor } from "./bits";
import { whenText } from "./logic";
import type { Ack } from "./types";

export function AcksList({ acks, onDone }: { acks: Ack[]; onDone: () => void }) {
  const [error, setError] = useState("");
  async function ack(a: Ack) { setError(""); try { await book.ack(a.id); onDone(); } catch (e) { setError(errText(e)); } }
  if (!acks.length) return null;
  return (
    <Card data-testid="acks" className="mb-4">
      <CardHeader title="Changed since you last looked" subtitle="A change to a setting, safety rule or SOP asks you to confirm you have read and understood it." />
      <ul className="divide-y divide-line">
        {acks.map((a) => (
          <li key={a.id} className="flex flex-wrap items-center gap-2 px-4 py-2 text-sm" data-testid="ack">
            <Link href={`/book/${enc(a.page_id)}#section-${enc(a.section_id)}`} className="font-medium text-accent-strong hover:underline">{a.headline}</Link>
            <span className="text-xs text-ink-muted">version {a.version} · {whenText(a.created_at)}</span>
            {a.required ? <Badge tone="accent">Please acknowledge</Badge> : <Badge>For your information</Badge>}
            <Button size="sm" variant={a.required ? "primary" : "secondary"} className="ml-auto" onClick={() => void ack(a)}>{a.required ? "Read and understood" : "Got it"}</Button>
          </li>))}
      </ul>
      {error && <p role="alert" className="px-4 pb-3 text-sm text-danger">{error}</p>}
    </Card>
  );
}

/** The signed-in person's open notices for one page. */
export function AcksPanel({ pageId, onDone }: { pageId: string; onDone: () => void }) {
  const actor = useActor();
  const { data, reload } = useLoad(() => book.myAcks(), [actor.id]);
  const mine = (data ?? []).filter((a) => a.page_id === pageId);
  return <AcksList acks={mine} onDone={() => { reload(); onDone(); }} />;
}
