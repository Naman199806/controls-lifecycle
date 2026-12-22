"use client";
/**
 * A guest link (brief 200): one ticket for an outside OEM tech or contractor. They can read it and comment, nothing else.
 * No login: the address carries a token that expires and can be revoked. Owners, followers and other tickets stay hidden.
 */
import { BarePage } from "@/components/shell/bare-page";
import { useState } from "react";
import { Button, Card, CardHeader, EmptyState, Field } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { readAllTickets } from "../tickets/store";
import { STATUS_LABEL, whenText } from "../tickets/logic";
import { useTickets } from "../tickets/store";
import { guestComment, useLink } from "./access-store";
import { guestView } from "./logic";
import { SERVER_MODE } from "../tickets/server-store";
import { guestCommentServer, usePublicGuest } from "./server-teams";

const MESSAGE = { expired: "This link has expired. Ask the plant for a new one.", revoked: "This link was switched off by the plant.", unknown: "This link is not valid." };

/** Signed in: the one ticket the link names, from the server by token; comments go back the same way. */
function ServerGuestView({ token }: { token: string }) {
  const g = usePublicGuest(token);
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  const v = g.ticket;
  return (
    <div data-bare-page className="min-h-screen bg-surface-sunken p-4 sm:p-6"><BarePage />
      {g.state === "loading" ? <Loading label="Opening the link…" /> : g.state === "gone" || !v ? (
        <div className="mx-auto max-w-md pt-16"><EmptyState title="This link does not open" body="This link is not valid, has expired or was switched off by the plant." /></div>
      ) : (
        <main aria-label="Guest ticket" className="mx-auto max-w-2xl space-y-4">
          <Card>
            <CardHeader title={`#${v.number} · ${v.title}`} />
            <div className="space-y-2 px-4 py-3 text-sm text-ink">
              <p className="text-ink-muted">{v.machine ? `${v.machine} · ` : ""}{v.status} · {v.priority}{v.fault_code ? ` · ${v.fault_code}` : ""}</p>
              {v.description && <p className="whitespace-pre-wrap">{v.description}</p>}
            </div>
            <ul aria-label="Comments" className="divide-y divide-line border-t border-line">
              {v.comments.length === 0 && <li className="px-4 py-3 text-sm text-ink-muted">No comments yet.</li>}
              {v.comments.map((c) => <li key={c.id} className="px-4 py-3 text-sm"><p className="text-xs text-ink-muted">{c.by} · {whenText(c.at)}</p><p className="whitespace-pre-wrap text-ink">{c.text}</p></li>)}
            </ul>
            <form className="space-y-2 border-t border-line p-4" onSubmit={async (e) => { e.preventDefault(); const r = await guestCommentServer(token, text); setMsg(r ?? ""); if (!r) { setText(""); g.reload(); } }}>
              <Field label="Add a comment"><textarea aria-label="Add a comment" value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={4000} className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm" /></Field>
              <div className="flex items-center gap-3"><Button variant="primary" type="submit">Comment</Button>{msg && <p role="alert" className="text-sm text-danger">{msg}</p>}</div>
            </form>
          </Card>
        </main>
      )}
    </div>
  );
}

export function GuestView({ token }: { token: string }) {
  return SERVER_MODE ? <ServerGuestView token={token} /> : <LocalGuestView token={token} />;
}

function LocalGuestView({ token }: { token: string }) {
  const { link, state, ready } = useLink(token);
  const { ready: tReady } = useTickets();
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  // The guest is not signed in, so the viewer-filtered list is the wrong source: read the one ticket the link names.
  const ticket = state === "ok" && link?.ticket_id ? readAllTickets().find((t) => t.id === link.ticket_id) ?? null : null;
  const v = ticket ? guestView(ticket) : null;
  return (
    <div data-bare-page className="min-h-screen bg-surface-sunken p-4 sm:p-6"><BarePage />
      {!ready || !tReady ? <Loading label="Opening the link…" /> : state !== "ok" || !v ? (
        <div className="mx-auto max-w-md pt-16"><EmptyState title="This link does not open" body={state === "ok" ? "The ticket is not available." : MESSAGE[state]} /></div>
      ) : (
        <main aria-label="Guest ticket" className="mx-auto max-w-2xl space-y-4">
          <header className="space-y-1">
            <p className="text-xs text-ink-muted">Shared with {link?.label} until {link?.expires_at ? new Date(link.expires_at).toLocaleDateString() : "revoked"}. You can read this and comment.</p>
            <h1 className="text-xl font-semibold text-ink [overflow-wrap:anywhere]"><span className="text-ink-muted">{v.number}</span> {v.title}</h1>
            <p className="text-sm text-ink-muted">{STATUS_LABEL[v.status]} · {v.priority}{v.machine ? ` · ${v.machine}` : ""}{v.line ? ` · ${v.line}` : ""}{v.fault_code ? ` · fault ${v.fault_code}` : ""}</p>
          </header>
          <Card>
            <CardHeader title="Problem" />
            <p className="whitespace-pre-wrap px-4 py-3 text-sm text-ink">{v.description || "No description."}</p>
          </Card>
          <Card>
            <CardHeader title="Comments" />
            <ul aria-label="Comments" className="divide-y divide-line">
              {!v.comments.length && <li className="px-4 py-3 text-sm text-ink-muted">No comments yet.</li>}
              {v.comments.map((c) => <li key={c.id} className="px-4 py-3 text-sm"><p className="text-xs text-ink-muted">{c.by} · {whenText(c.at)}</p><p className="whitespace-pre-wrap text-ink">{c.text}</p></li>)}
            </ul>
            <form className="space-y-2 border-t border-line p-4" onSubmit={(e) => { e.preventDefault(); const r = guestComment(token, text); setMsg(r ?? ""); if (!r) setText(""); }}>
              <Field label="Add a comment"><textarea aria-label="Add a comment" value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={4000} className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm" /></Field>
              <div className="flex items-center gap-3"><Button variant="primary" type="submit">Comment</Button>{msg && <p role="alert" className="text-sm text-danger">{msg}</p>}</div>
            </form>
          </Card>
        </main>
      )}
    </div>
  );
}
