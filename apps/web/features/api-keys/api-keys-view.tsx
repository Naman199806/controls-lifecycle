"use client";
import { useMemo, useState, useSyncExternalStore } from "react";
import { FormField } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Badge, Button, Card, cx, EmptyState, Input } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, CopyField, Dialog, Notice } from "@/features/tenants/settings-ui";
import { useApiKeysT } from "@/lib/i18n/apikeys";
import type { ApiKey } from "@/lib/types";
import { createKey, lineChoices, listKeys, revokeKey, setKeyLines, type LineChoice } from "./api";
import { keyColumns } from "./columns";
import { LinePicker } from "./line-picker";
import { GRANTABLE_SCOPES, isCollectorKey, isRevoked, proposedLines, sortKeys, validateKeyInput } from "./logic";

type Lines = { lines: LineChoice[] | null; error: unknown };

/** Create form, then the one-time key in the same dialog. `startLine` is the line being connected, already ticked. */
function CreateKeyDialog({ open, startLine, lines, onClose, onCreated }: {
  open: boolean; startLine: string | null; lines: Lines; onClose: () => void; onCreated: () => void;
}) {
  const { t } = useApiKeysT();
  const startScopes = startLine ? ["ingest:write", "jobs:read"] : ["read"];
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(startScopes);
  const [lineIds, setLineIds] = useState<string[]>(startLine ? [startLine] : []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [created, setCreated] = useState<{ key: string; name: string } | null>(null);
  const collector = isCollectorKey(scopes);
  const invalid = validateKeyInput(name, scopes, lineIds);
  const [nameTouched, setNameTouched] = useState(false);
  const dirty = name !== "" || scopes.join() !== startScopes.join();
  const toggle = (s: string) => setScopes((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]));

  function close() {
    setName(""); setScopes(["read"]); setLineIds([]); setError(null); setCreated(null); setBusy(false);
    onClose();
  }

  if (created) {
    return (
      <Dialog open={open} onClose={close} title={t("apikeys.created_title", { name: created.name })}
        description={t("apikeys.created_intro")}
        footer={<Button variant="primary" onClick={close}>{t("apikeys.saved")}</Button>}>
        <CopyField label={t("apikeys.new_key")} value={created.key} />
        <Notice tone="accent">{t("apikeys.once")}</Notice>
      </Dialog>
    );
  }

  return (
    <Dialog open={open} dirty={dirty && !busy} onClose={close} title={t("apikeys.create")} description={t("apikeys.create_intro")}>
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        if (invalid) { setError(new Error(t(invalid))); return; }
        setBusy(true); setError(null);
        try {
          const r = await createKey({ name: name.trim(), scopes, ...(collector ? { line_ids: lineIds } : {}) });
          setCreated({ key: r.key, name: r.record.name });
          onCreated();
        } catch (err) { setError(err); } finally { setBusy(false); }
      }}>
        <FormField id="api-key-name" label={t("apikeys.name")} required hint={t("apikeys.name_hint")}
          error={nameTouched && !name.trim() ? t("apikeys.name_needed") : null}>
          <Input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} onBlur={() => setNameTouched(true)} placeholder={t("apikeys.name_example")} autoFocus />
        </FormField>
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">{t("apikeys.scopes")}</legend>
          <div className="grid grid-cols-2 gap-1 sm:grid-cols-3">
            {GRANTABLE_SCOPES.map((s) => (
              <label key={s} className={cx("flex min-h-10 cursor-pointer items-center gap-2 rounded-md border px-2 font-mono text-xs",
                scopes.includes(s) ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:bg-surface-sunken")}>
                <input type="checkbox" className="accent-accent" checked={scopes.includes(s)} onChange={() => toggle(s)} />{s}
              </label>
            ))}
          </div>
        </fieldset>
        {collector && <LinePicker {...lines} value={lineIds} onChange={setLineIds} />}
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
          <Button onClick={close}>{t("apikeys.cancel")}</Button>
          <Button type="submit" variant="primary" disabled={busy || !!invalid} title={invalid ? t(invalid) : ""}>{busy ? t("apikeys.creating") : t("apikeys.create_key")}</Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Tie an older key to its lines (the ones it sent for are proposed), or change the lines of a tied one. */
function LinesDialog({ k, lines, onClose, onSaved }: { k: ApiKey; lines: Lines; onClose: () => void; onSaved: () => void }) {
  const { t } = useApiKeysT();
  const tying = !k.line_ids;
  const [lineIds, setLineIds] = useState<string[]>(() => proposedLines(k));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return (
    <Dialog open onClose={onClose} title={t(tying ? "apikeys.tie_title" : "apikeys.change_title", { name: k.name })}
      description={t(!tying ? "apikeys.change_intro" : k.sent_line_ids?.length ? "apikeys.tie_proposed" : "apikeys.tie_nothing")}>
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true); setError(null);
        try { await setKeyLines(k.id, lineIds); onSaved(); } catch (err) { setError(err); setBusy(false); }
      }}>
        <LinePicker {...lines} value={lineIds} onChange={setLineIds} />
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
          <Button onClick={onClose}>{t("apikeys.cancel")}</Button>
          <Button type="submit" variant="primary" disabled={busy || !lineIds.length}>{busy ? t("apikeys.saving") : t(tying ? "apikeys.tie_confirm" : "apikeys.save_lines")}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Scopes({ scopes }: { scopes: string[] }) {
  return <span className="flex flex-wrap gap-1">{scopes.map((s) => <span key={s} className="rounded bg-surface-sunken px-1.5 py-0.5 font-mono text-xs text-ink-muted">{s}</span>)}</span>;
}

const noChanges = () => () => {};

export function ApiKeysView() {
  const { t } = useApiKeysT();
  const { data, error, reload } = useLoad(listKeys, []);
  const loaded = useLoad(lineChoices, []);
  const lines: Lines = { lines: loaded.data ?? null, error: loaded.error };
  // ?line= comes from the connect wizard, ?tie= from the plant PC fleet. The server renders without either.
  const asked = new URLSearchParams(useSyncExternalStore(noChanges, () => window.location.search, () => ""));
  const [opened, setCreating] = useState<boolean | null>(null);        // null: as the address asks
  const [picked, setTieId] = useState<string | null | undefined>(undefined);
  const startLine = opened === null ? asked.get("line") : null;
  const creating = opened ?? !!startLine;
  const tieId = picked === undefined ? asked.get("tie") : picked;
  const [revoking, setRevoking] = useState<ApiKey | null>(null);
  const [busy, setBusy] = useState(false);
  const [revokeError, setRevokeError] = useState<unknown>(null);

  async function revoke() {
    if (!revoking) return;
    setBusy(true); setRevokeError(null);
    try { await revokeKey(revoking.id); setRevoking(null); reload(); } catch (e) { setRevoking(null); setRevokeError(e); } finally { setBusy(false); }
  }

  const keys = data ? sortKeys(data) : null;
  const tying = data?.find((k) => k.id === tieId && k.collector && !isRevoked(k)) ?? null;
  const names = useMemo(() => new Map((loaded.data ?? []).map((l) => [l.id, l.name])), [loaded.data]);
  const columns = useMemo<Column<ApiKey>[]>(() => {
    const all = keyColumns(t, names);
    const text = (id: string, k: ApiKey) => String(all.find((c) => c.id === id)!.value(k));
    const cells: Record<string, Column<ApiKey>["cell"]> = {
      name: (k) => <span className={cx("font-medium", isRevoked(k) && "text-ink-muted")}>{k.name}</span>,
      prefix: (k) => <span className="font-mono text-xs">{k.prefix}…</span>,
      scopes: (k) => <Scopes scopes={k.scopes} />,
      lines: (k) => (!k.collector ? <span className="text-xs text-ink-muted">{t("apikeys.not_collector")}</span>
        : k.opens_every_line ? <Badge tone="accent">{t("apikeys.every_line")}</Badge> : <span className="text-sm">{text("lines", k)}</span>),
      last_used: (k) => text("last_used", k),
      status: (k) => (isRevoked(k) ? <Badge tone="danger">{t("apikeys.revoked_on", { date: k.revoked_at!.slice(0, 10) })}</Badge> : <Badge tone="success">{t("apikeys.active")}</Badge>),
      actions: (k) => (isRevoked(k) ? null : (
        <span className="flex flex-wrap justify-end gap-2">
          {k.collector && <Button size="sm" onClick={() => setTieId(k.id)}>{t(k.line_ids ? "apikeys.change" : "apikeys.tie")}</Button>}
          <Button size="sm" variant="danger" onClick={() => setRevoking(k)}>{t("apikeys.revoke")}</Button>
        </span>
      )),
    };
    return all.map((c) => ({ ...c, cell: cells[c.id] }));
  }, [t, names, setTieId]);
  const createBtn = <Button variant="primary" onClick={() => setCreating(true)}>{t("apikeys.create")}</Button>;

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0 flex-1 basis-64">
            <h2 className="text-sm font-semibold text-ink">{t("apikeys.title")}</h2>
            <p className="mt-0.5 text-xs text-ink-muted">{t("apikeys.intro")}</p>
          </div>
          {keys && keys.length > 0 && createBtn}
        </div>
        <div className="px-4 py-3">
          {revokeError != null && <div className="mb-3"><ErrorNotice error={revokeError} /></div>}
          <DataTable<ApiKey> tableId="api-keys" label={t("apikeys.title")} noun={{ one: t("apikeys.one"), many: t("apikeys.many") }} columns={columns} rows={keys} error={error}
            rowId={(k) => k.id} rowTestId="api-key-row" csvName="api-keys" maxHeightClass="max-h-none"
            toolbar={keys && keys.length > 0 ? createBtn : undefined}
            empty={<EmptyState title={t("apikeys.empty_title")} body={t("apikeys.empty_body")} action={createBtn} />} />
        </div>
      </Card>

      {creating && <CreateKeyDialog open startLine={startLine} lines={lines} onClose={() => { setCreating(false); }} onCreated={reload} />}
      {tying && <LinesDialog key={tying.id} k={tying} lines={lines} onClose={() => setTieId(null)} onSaved={() => { setTieId(null); reload(); }} />}
      <ConfirmDialog open={!!revoking} busy={busy} onClose={() => setRevoking(null)} onConfirm={revoke}
        title={t("apikeys.revoke_title", { name: revoking?.name ?? "" })} body={t("apikeys.revoke_body")} confirmLabel={t("apikeys.revoke_key")} />
    </div>
  );
}
