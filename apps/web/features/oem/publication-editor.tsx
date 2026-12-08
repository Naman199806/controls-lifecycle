"use client";
/** New publication: a manual (link), a fault-code set (pasted list) or a service bulletin. Saved as a draft;
 *  publishing is a separate step on the publication page. */
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, Card, CardHeader, Field, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { createPublication, listProducts } from "./api";
import { KIND_LABEL, SEVERITY_LABEL, isHttps, parseFaultCodes } from "./logic";
import type { Membership, PublicationBody, PublicationKind, Severity } from "./types";
import { useLoad } from "./use-load";

const TEXTAREA = "block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus-visible:outline-2 focus-visible:outline-accent";
const SAMPLE = "E-101 | Bottle jammed in the infeed star wheel | Fallen bottle; Sensor B12 dirty | Clear the infeed with the machine locked out\nE-114 | Fill valve did not close | Worn valve seal | Replace seal kit 42-SK-12";

export function PublicationEditor({ m }: { m: Membership }) {
  const router = useRouter();
  const products = useLoad(() => listProducts(m.org.id), [m.org.id]);
  const [kind, setKind] = useState<PublicationKind>("fault_code_set");
  const [productId, setProductId] = useState("");
  const [title, setTitle] = useState("");
  const [severity, setSeverity] = useState<Severity>("advisory");
  const [url, setUrl] = useState("");
  const [revision, setRevision] = useState("");
  const [codesText, setCodesText] = useState("");
  const [summary, setSummary] = useState("");
  const [action, setAction] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const parsed = parseFaultCodes(codesText);
  const product = productId || products.data?.[0]?.id || "";

  function body(): PublicationBody | string {
    if (kind === "manual") return isHttps(url) ? { url: url.trim(), ...(revision.trim() ? { revision: revision.trim() } : {}) } : "Give the manual's https link.";
    if (kind === "fault_code_set") {
      if (parsed.bad.length) return `Lines ${parsed.bad.join(", ")} could not be read: each line needs a code and a meaning, causes or remedy, and no code twice.`;
      return parsed.codes.length ? { codes: parsed.codes } : "Paste at least one fault code.";
    }
    return summary.trim() ? { summary: summary.trim(), ...(action.trim() ? { action: action.trim() } : {}) } : "A bulletin needs a summary.";
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    const b = body();
    if (typeof b === "string") { setError(new Error(b)); return; }
    setBusy(true);
    setError(null);
    try {
      const p = await createPublication(m.org.id, { product_id: product, kind, title: title.trim(), body: b,
        severity: kind === "service_bulletin" ? severity : null });
      router.push(`/oem/publications/${p.id}`);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  if (!products.data) return products.error ? <ErrorNotice error={products.error} /> : <Skeleton className="h-64" />;

  return (
    <div className="space-y-4">
      <PageHeader eyebrow={m.org.name} title="New publication"
        description="Saved as a draft. Plants see it only after you publish, on every line that runs the model." />
      <form onSubmit={save} className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <Card>
          <CardHeader title="What you publish" />
          <div className="grid gap-3 px-4 py-3">
            <fieldset>
              <legend className="mb-1 text-xs font-medium text-ink-muted">Type</legend>
              <div className="flex flex-wrap gap-2">
                {(Object.keys(KIND_LABEL) as PublicationKind[]).map((k) => (
                  <label key={k} className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-md border border-line px-3 has-[:checked]:border-accent has-[:checked]:bg-accent-soft">
                    <input type="radio" name="kind" value={k} checked={kind === k} onChange={() => setKind(k)} className="accent-[var(--color-accent)]" />
                    {KIND_LABEL[k]}
                  </label>
                ))}
              </div>
            </fieldset>
            <Field label="Title"><Input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={300}
              placeholder={kind === "service_bulletin" ? "SB-12 Star wheel bearing lot 7" : kind === "manual" ? "FX-200 operating manual" : "FX-200 alarm list rev C"} /></Field>

            {kind === "manual" && (
              <div className="grid gap-3 sm:grid-cols-[2fr_1fr]">
                <Field label="Link (https)" hint="Plants open the manual from your site."><Input value={url} onChange={(e) => setUrl(e.target.value)} type="url" placeholder="https://docs.example.com/fx200/manual.pdf" /></Field>
                <Field label="Revision"><Input value={revision} onChange={(e) => setRevision(e.target.value)} maxLength={60} placeholder="C" /></Field>
              </div>
            )}
            {kind === "fault_code_set" && (
              <Field label="Fault codes" hint="One per line: code | meaning | causes (separate with ;) | remedy. Tabs from a spreadsheet work too.">
                <textarea value={codesText} onChange={(e) => setCodesText(e.target.value)} rows={10} className={`${TEXTAREA} font-mono`} placeholder={SAMPLE} />
              </Field>
            )}
            {kind === "fault_code_set" && codesText.trim() && (
              <p className="text-xs text-ink-muted" aria-live="polite">
                {parsed.codes.length} codes read{parsed.bad.length ? `, lines ${parsed.bad.join(", ")} not read` : ""}.
              </p>
            )}
            {kind === "service_bulletin" && (
              <>
                <Field label="Summary"><textarea value={summary} onChange={(e) => setSummary(e.target.value)} rows={4} maxLength={4000} className={TEXTAREA} placeholder="What is wrong, which units, since when." /></Field>
                <Field label="What plants should do"><textarea value={action} onChange={(e) => setAction(e.target.value)} rows={3} maxLength={2000} className={TEXTAREA} placeholder="Inspect at the next planned stop." /></Field>
              </>
            )}
          </div>
        </Card>
        <Card className="self-start">
          <CardHeader title="Where it goes" />
          <div className="grid gap-3 px-4 py-3">
            <Field label="Model">
              <Select value={product} onChange={(e) => setProductId(e.target.value)} required>
                {products.data.map((p) => <option key={p.id} value={p.id}>{p.model}{p.family ? ` · ${p.family}` : ""}</option>)}
              </Select>
            </Field>
            {kind === "service_bulletin" && (
              <Field label="Severity">
                <Select value={severity} onChange={(e) => setSeverity(e.target.value as Severity)}>
                  {(Object.keys(SEVERITY_LABEL) as Severity[]).map((s) => <option key={s} value={s}>{SEVERITY_LABEL[s]}</option>)}
                </Select>
              </Field>
            )}
            <p className="text-xs text-ink-muted">Plants see this labelled &quot;Published by {m.org.name}&quot;. Your fault codes rank above codes the plant&apos;s AI extracted from manuals.</p>
            {error != null && <ErrorNotice error={error} />}
            <Button type="submit" variant="primary" disabled={busy || !product || !title.trim()}>{busy ? "Saving…" : "Save draft"}</Button>
          </div>
        </Card>
      </form>
    </div>
  );
}
