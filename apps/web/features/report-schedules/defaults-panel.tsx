"use client";
/** Admins: default subscriptions per role. The worker subscribes people who have no row for that report yet; anyone who
 *  unsubscribed stays unsubscribed. */
import { useMemo } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Button } from "@/components/ui/primitives";
import { SubscribeForm } from "./subscribe-form";
import { CHANNEL_SHORT, whenText } from "./logic";
import type { Channel, DefaultSub, NewSubscription, PackInfo } from "./types";

export function DefaultsPanel({ packs, channels, tz, roles, defaults, onSave, onRemove }: {
  packs: PackInfo[]; channels: Record<Channel, boolean>; tz: string; roles: string[]; defaults: DefaultSub[] | null;
  onSave: (body: NewSubscription, role: string) => Promise<void>; onRemove: (id: string) => Promise<void>;
}) {
  const title = (k: string) => packs.find((p) => p.key === k)?.title ?? k;
  const columns = useMemo<Column<DefaultSub>[]>(() => [
    { id: "role", header: "Who", pinned: true, phone: 1, value: (d) => (d.role_key === "*" ? "Everyone" : d.role_key.replace(/_/g, " ")) },
    { id: "pack", header: "Report", phone: 2, value: (d) => title(d.pack_key) },
    { id: "channel", header: "Channel", value: (d) => CHANNEL_SHORT[d.channel] },
    { id: "when", header: "When", phone: 3, value: (d) => whenText(packs.find((p) => p.key === d.pack_key) ?? { cadence: "weekly" }, { ...d, tz: "their own time zone" }) },
    { id: "remove", header: "", sortable: false, value: () => "",
      cell: (d) => <Button size="sm" onClick={(e) => { e.stopPropagation(); void onRemove(d.id); }} aria-label={`Remove default for ${d.role_key}`}>Remove</Button>,
      card: () => null },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [packs]);
  return (
    <div className="space-y-4" data-testid="defaults-panel">
      <p className="text-sm text-ink-muted">A default subscribes everyone in a role the next time the worker runs, in their own time zone. People can still pause or unsubscribe, and a default never signs them up again.</p>
      <DataTable<DefaultSub> tableId="report-defaults" label="Default subscriptions" noun={{ one: "default", many: "defaults" }} columns={columns} rows={defaults}
        rowId={(d) => d.id} emptyText={{ title: "No defaults yet", body: "Add one below to start reports for a whole role." }} />
      <SubscribeForm packs={packs} channels={channels} tz={tz} roles={roles} label="Add default" onSave={onSave} />
    </div>
  );
}
