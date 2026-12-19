"use client";
/** Settings > Links (brief 206): every shift board and guest link in one list, with who made it, when it expires, when it was
 *  last opened and a one-click revoke. Boards expire after 30 days, guest links after 7 unless the maker chose otherwise. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, EmptyState, Td, Th } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { listLinks, revokeLink } from "./api";
import { linkExpiry, linkLastOpened, linkTarget } from "./logic";
import type { LinkItem } from "./types";
import { NamedTable } from "@/components/ui/named-table";

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function LinksView() {
  const [all, setAll] = useState(false);
  const { data, error, reload } = useLoad(() => listLinks(all), [all]);
  const [target, setTarget] = useState<LinkItem | null>(null);
  const [busy, setBusy] = useState(false);
  const [fail, setFail] = useState<unknown>(null);
  const [note, setNote] = useState<string | null>(null);

  async function revoke() {
    if (!target) return;
    setBusy(true); setFail(null);
    try { await revokeLink(target.id); setNote(`Revoked: ${linkTarget(target)}. It stopped working straight away.`); setTarget(null); reload(); }
    catch (e) { setFail(e); setTarget(null); } finally { setBusy(false); }
  }

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-72">
          <h2 className="text-sm font-semibold text-ink">Links that need no login</h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            Shift boards and guest links. Anyone holding one can open it without signing in, so keep this list short.
            {data ? ` Boards expire after ${data.defaults.board_days} days, guest links after ${data.defaults.guest_days}.` : ""}
          </p>
        </div>
        <label className="flex min-h-9 items-center gap-2 text-xs text-ink-muted">
          <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Show expired and revoked
        </label>
      </div>
      <div className="px-4 py-3">
        {note && <div className="mb-3"><Notice tone="success" role="status">{note}</Notice></div>}
        {(error ?? fail) != null && <div className="mb-3"><ErrorNotice error={error ?? fail} /></div>}
        {!data && !error ? <ListSkeleton rows={3} label="Loading links" /> : data && data.items.length === 0 ? (
          <EmptyState title="No links are open" body="Make a shift-board link or a guest link from Teams. They appear here with who made them and when they expire." />
        ) : data && (
          <div className="overflow-x-auto rounded-lg border border-line">
            <NamedTable className="w-full min-w-[44rem] border-collapse text-sm">
              <thead><tr><Th>Link</Th><Th>Made by</Th><Th>Expires</Th><Th>Last opened</Th><Th><span className="sr-only">Actions</span></Th></tr></thead>
              <tbody>
                {data.items.map((l) => (
                  <tr key={l.id} className="align-top last:[&>td]:border-b-0" data-link={l.id}>
                    <Td>
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone={l.kind === "board" ? "info" : "neutral"}>{l.kind === "board" ? "Shift board" : "Guest"}</Badge>
                        {l.status !== "active" && <Badge tone="danger">{l.status}</Badge>}
                      </div>
                      <p className="mt-1 text-ink">{linkTarget(l)}</p>
                    </Td>
                    <Td className="whitespace-nowrap">{l.created_by_name ?? "A plant admin"}<p className="text-xs text-ink-muted">{when(l.created_at)}</p></Td>
                    <Td className="whitespace-nowrap">{linkExpiry(l)}{l.expires_at && <p className="text-xs text-ink-muted">{when(l.expires_at)}</p>}</Td>
                    <Td className="whitespace-nowrap text-ink-muted">{linkLastOpened(l)}</Td>
                    <Td className="text-right">
                      {l.status === "active" && <Button variant="danger" onClick={() => setTarget(l)} aria-label={`Revoke ${linkTarget(l)}`}>Revoke</Button>}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </NamedTable>
          </div>
        )}
      </div>
      <ConfirmDialog open={!!target} title="Revoke this link?" confirmLabel="Revoke link" busy={busy} onClose={() => setTarget(null)} onConfirm={revoke}
        body={target ? `${linkTarget(target)} will stop working for everyone holding it, straight away. This cannot be undone; you would make a new link.` : ""} />
    </Card>
  );
}
