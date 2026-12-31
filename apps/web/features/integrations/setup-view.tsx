"use client";
/** Settings › Integrations › one CMMS (brief 146): how to create a read-only key (live) or which report to export (file). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { STAFF_READ } from "@/features/access/logic";
import { useMayRead } from "@/features/access/may-read";
import { Badge, Button, ButtonLink, Card, CardHeader, cx, Field, Input } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { connectIntegration, listIntegrations, testConnection } from "./api";
import { connectBody, isConnected, REASON_TEXT, resourceLabel, testBody, validateConnect, type ConnectForm, type KeyMode } from "./logic";
import type { IntegrationTestOut } from "./types";
import { TYPICAL_NOTE, type FileGuide, type Guide, type LiveGuide } from "./vendors";

const BACK = "/settings/integrations";

function DocLinks({ guide }: { guide: Guide }) {
  return (
    <p className="text-xs text-ink-muted">
      From {guide.label}&apos;s documentation, checked {guide.checked}:{" "}
      {guide.docs.map((d, i) => (
        <span key={d.url}>{i > 0 && " · "}<a className="text-accent-strong underline-offset-2 hover:underline" href={d.url} target="_blank" rel="noreferrer">{d.label}</a></span>
      ))}
    </p>
  );
}

/** The result of "Test connection": what was read (counts, field names), or one reason and its fix. */
export function TestResult({ result }: { result: IntegrationTestOut }) {
  if (!result.ok) {
    const r = result.reason ? REASON_TEXT[result.reason] : null;
    return (
      <Notice tone="danger">
        <span className="font-semibold">{r?.title ?? "Test failed"}</span>
        {result.status ? <span className="text-xs"> (HTTP {result.status})</span> : null}: {result.message ?? r?.fix[result.kind]}
      </Notice>
    );
  }
  return (
    <div className="space-y-2">
      <Notice tone={result.mapping_ok ? "success" : "accent"}>
        {result.mapping_ok
          ? <>Connection works. Read with {result.requests} read-only requests; nothing was saved or changed.</>
          : <>Connection works, but a field we need was not found. See the rows marked below; the sync would skip those records.</>}
      </Notice>
      <ul className="divide-y divide-line rounded-md border border-line" aria-label="What the test read">
        {result.resources.map((r) => (
          <li key={r.resource} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-3 py-2 text-sm">
            <span className="font-medium text-ink">{resourceLabel(r.resource)}</span>
            <span className="tabular-nums text-ink">{r.count.toLocaleString()}{r.complete ? "" : "+"} <span className="text-xs text-ink-muted">{r.complete ? "records" : "on the first page"}</span></span>
            <span className="basis-full text-xs text-ink-muted">
              {r.count === 0 ? "No records yet." : r.missing_required.length
                ? <span className="text-danger">Missing: {r.missing_required.join(", ")}</span>
                : <>Found {r.found.join(", ")}{r.missing.length ? <> · not filled in: {r.missing.join(", ")}</> : null}</>}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function LiveSetup({ guide }: { guide: LiveGuide }) {
  const page = useLoad(listIntegrations, []);
  const vault = page.data?.vault_available ?? false;
  const existing = page.data?.items.find((i) => i.kind === guide.vendor);
  const [mode, setMode] = useState<KeyMode | null>(null);
  const [form, setForm] = useState<ConnectForm>({ apiKey: "", secretEnv: "", baseUrl: "", organizationId: "" });
  const [result, setResult] = useState<IntegrationTestOut | null>(null);
  const [busy, setBusy] = useState<"test" | "connect" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [connected, setConnected] = useState(false);
  // Brief 392: a secret our host holds is Racklore's to name; a company pastes its own key.
  const staff = useMayRead(STAFF_READ) === true;
  const keyMode: KeyMode = mode ?? (vault || !staff ? "paste" : "env");
  const invalid = validateConnect(guide.vendor, keyMode, form);
  const set = (k: keyof ConnectForm) => (e: { target: { value: string } }) => {
    setForm((f) => ({ ...f, [k]: k === "secretEnv" ? e.target.value.toUpperCase() : e.target.value }));
    setResult(null);
  };

  async function runTest() {
    if (invalid) { setError(new Error(invalid)); return; }
    setBusy("test"); setError(null); setResult(null);
    try { setResult(await testConnection(testBody(guide.vendor, keyMode, form))); } catch (e) { setError(e); } finally { setBusy(null); }
  }

  async function connect() {
    setBusy("connect"); setError(null);
    try {
      await connectIntegration(connectBody(guide.vendor, keyMode, form));
      setForm({ apiKey: "", secretEnv: "", baseUrl: "", organizationId: "" });
      setConnected(true);
    } catch (e) { setError(e); } finally { setBusy(null); }
  }

  const modes: { id: KeyMode; label: string; hint: string; disabled?: boolean }[] = [
    { id: "paste", label: "Paste the key", hint: vault ? "Stored encrypted in Supabase Vault; never shown again." : "Not available: this server has no Supabase Vault.", disabled: !vault },
    { id: "env", label: "Use a host secret", hint: "Your operator sets an environment variable on the server; you enter its name." },
  ];
  const offered = modes.filter((m) => m.id !== "env" || staff);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title={`1. Create a key in ${guide.label}`} subtitle="Takes about two minutes, in your own browser." />
        <div className="space-y-3 px-4 py-3">
          <ol className="list-decimal space-y-1.5 pl-5 text-sm text-ink">
            {guide.steps.map((s) => <li key={s}>{s}</li>)}
          </ol>
          <Notice tone="info">{guide.readOnlyNote}</Notice>
          <DocLinks guide={guide} />
        </div>
      </Card>

      <Card>
        <CardHeader title="2. Paste it and test" subtitle="The test reads one page of each list and shows counts and field names only." />
        {page.error != null ? <div className="p-4"><ErrorNotice error={page.error} /></div> : !page.data ? <div className="p-4"><ListSkeleton rows={2} label="Loading" /></div> : (
          <form className="space-y-4 px-4 py-3" onSubmit={(e) => { e.preventDefault(); void runTest(); }}>
            {existing && isConnected(existing) && !connected && (
              <Notice tone="info">{guide.label} is already connected. Testing and connecting here replaces its key.</Notice>
            )}
            {guide.vendor === "fiix" && (
              <Field label="Fiix address" hint="The address you sign in at, for example https://acme.macmms.com.">
                <Input required value={form.baseUrl} onChange={set("baseUrl")} placeholder="https://acme.macmms.com" inputMode="url" autoComplete="off" />
              </Field>
            )}
            <fieldset>
              <legend className="mb-1 text-xs font-medium text-ink">Where the key lives</legend>
              <div className="grid gap-2 sm:grid-cols-2">
                {offered.map((m) => (
                  <label key={m.id} className={cx("flex min-h-10 cursor-pointer items-start gap-2 rounded-md border px-3 py-2 text-sm",
                    m.disabled ? "cursor-not-allowed border-line text-ink-faint" : keyMode === m.id ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:bg-surface-sunken")}>
                    <input type="radio" name="key-mode" className="mt-1 accent-accent" checked={keyMode === m.id} disabled={m.disabled} onChange={() => { setMode(m.id); setResult(null); }} />
                    <span><span className="block font-medium">{m.label}</span><span className="block text-xs">{m.hint}</span></span>
                  </label>
                ))}
              </div>
            </fieldset>
            {keyMode === "paste" ? (
              <Field label={guide.keyLabel} hint={guide.keyFormat}>
                <Input required type="password" autoComplete="off" spellCheck={false} className="font-mono" value={form.apiKey} onChange={set("apiKey")} />
              </Field>
            ) : (
              <Field label="Host secret name" hint="Must start with CMMS_. The key itself never passes through this page.">
                <Input required autoComplete="off" spellCheck={false} className="font-mono" value={form.secretEnv} onChange={set("secretEnv")} placeholder={`CMMS_${guide.vendor.toUpperCase()}_PLANT`} />
              </Field>
            )}
            {guide.vendor === "maintainx" && (
              <Field label="Organization id (optional)" hint="Only for a key made for several organizations. Leave empty otherwise.">
                <Input inputMode="numeric" autoComplete="off" className="font-mono" value={form.organizationId} onChange={set("organizationId")} />
              </Field>
            )}
            {error != null && <ErrorNotice error={error} />}
            {result && <TestResult result={result} />}
            {connected && (
              <Notice tone="success">
                {guide.label} is connected. Run the first sync from <a className="font-medium underline" href={BACK}>Integrations</a>.
              </Notice>
            )}
            <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
              <Button type="submit" variant={result?.ok ? "secondary" : "primary"} disabled={busy !== null || !!invalid} title={invalid ?? ""}>
                {busy === "test" ? "Testing…" : "Test connection"}
              </Button>
              <Button variant={result?.ok ? "primary" : "secondary"} onClick={connect} disabled={busy !== null || !result?.ok || connected}
                title={result?.ok ? "" : "Test the connection first"}>
                {busy === "connect" ? "Connecting…" : existing && isConnected(existing) ? "Replace key" : `Connect ${guide.label}`}
              </Button>
            </div>
          </form>
        )}
      </Card>
    </div>
  );
}

function FileSetup({ guide }: { guide: FileGuide }) {
  return (
    <div className="space-y-4">
      <Notice tone="info">
        {guide.label} has no live connection yet: export two reports and upload them. Racklore reads copies; nothing is written back to {guide.label}.
      </Notice>
      {guide.exports.map((x, i) => (
        <Card key={x.what}>
          <CardHeader title={`${i + 1}. Export ${x.what.toLowerCase()}`}
            actions={x.confirmed ? <Badge tone="success">From vendor docs</Badge> : <Badge tone="neutral">Typical path</Badge>} />
          <div className="space-y-2 px-4 py-3 text-sm">
            <p className="text-ink">{x.steps}</p>
            {!x.confirmed && <p className="text-xs text-ink-muted">{TYPICAL_NOTE}</p>}
            <p className="text-xs text-ink-muted">Include these columns (others are fine):</p>
            <p className="break-words rounded-md bg-surface-sunken px-2 py-1.5 font-mono text-xs text-ink">{x.columns}</p>
          </div>
        </Card>
      ))}
      <Card>
        <CardHeader title={`${guide.exports.length + 1}. Upload`} subtitle="The migration center recognises these exports, maps the columns and shows a dry run before anything is saved." />
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <DocLinks guide={guide} />
          <ButtonLink variant="primary" href="/migrate">Open the migration center</ButtonLink>
        </div>
      </Card>
    </div>
  );
}

export function SetupView({ guide }: { guide: Guide }) {
  return (
    <div className="space-y-4">
      <div>
        <a href={BACK} className="text-xs font-medium text-accent-strong underline-offset-2 hover:underline">← All integrations</a>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <h2 className="text-base font-semibold text-ink">Set up {guide.label}</h2>
          <Badge tone={guide.mode === "live" ? "accent" : "neutral"}>{guide.mode === "live" ? "Live, read-only" : "File export"}</Badge>
        </div>
        <p className="mt-0.5 text-sm text-ink-muted">
          {guide.mode === "live"
            ? `Racklore reads assets, locations, parts and work orders from ${guide.label} every day. It never writes back.`
            : `Bring ${guide.label} assets and work-order history in as files.`}
        </p>
      </div>
      {guide.mode === "live" ? <LiveSetup guide={guide} /> : <FileSetup guide={guide} />}
    </div>
  );
}
