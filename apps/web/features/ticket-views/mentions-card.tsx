"use client";
/** Me › Alerts: the comments that @named me. */
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Card } from "@/components/ui/primitives";
import { usePersona } from "@/features/personas/persona-provider";
import { whenText } from "../tickets/logic";
import { SERVER_MODE } from "../tickets/server-store";
import { useTickets, useViewer } from "../tickets/store";
import { myMentions } from "./api";
import { mentionsFor, type Mention } from "./logic";

function Rows({ mentions }: { mentions: Mention[] }) {
  return (
    <Card>
      <section aria-label="Mentions" className="space-y-2 px-4 py-3">
        <h2 className="text-base font-semibold text-ink">Mentions</h2>
        {mentions.length === 0 ? <p className="text-sm text-ink-muted">Nobody has @mentioned you on a ticket.</p> : (
          <ul className="divide-y divide-line">
            {mentions.slice(0, 20).map((m) => (
              <li key={m.id} className="py-2 text-sm">
                <Link className="font-medium text-accent-strong hover:underline" href={`/tickets/${encodeURIComponent(m.ticket_id)}`}>{m.number} {m.title}</Link>
                <span className="block text-xs text-ink-muted">{m.by} mentioned you · {whenText(m.at)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </Card>
  );
}

function ServerMentions() {
  const [mentions, setMentions] = useState<Mention[]>([]);
  useEffect(() => {
    let live = true;
    myMentions().then((m) => { if (live) setMentions(m); }, () => { /* the alerts below still load */ });
    return () => { live = false; };
  }, []);
  return <Rows mentions={mentions} />;
}

function DemoMentions() {
  const { tickets } = useTickets();
  const viewer = useViewer();
  const { profile } = usePersona();
  const mentions = useMemo(() => (profile ? mentionsFor(tickets, viewer) : []), [tickets, viewer, profile]);
  return <Rows mentions={mentions} />;
}

export const MentionsCard = () => (SERVER_MODE ? <ServerMentions /> : <DemoMentions />);
