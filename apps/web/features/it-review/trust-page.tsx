"use client";
/** /trust: the public security page (brief 276). Summary, sub-processors and the downloadable pack for anyone; the
 *  filled-in questionnaire goes to a named person who asks for it. No login, no tracking, no customer data. */
import { BarePage } from "@/components/shell/bare-page";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { CompanyRetention } from "@/features/admin-data";
import { sendTrustRequest } from "./api";
import { validateTrustRequest } from "./logic";
import { ON_SITE_NOTE, PACK, PREFLIGHT, SUB_PROCESSORS, SUMMARY } from "./trust-content";
import type { TrustRequestIn } from "./types";

const EMPTY: TrustRequestIn = { name: "", email: "", company: "", note: "", website: "" };

function RequestForm() {
  const [f, setF] = useState<TrustRequestIn>(EMPTY);
  const [errs, setErrs] = useState<ReturnType<typeof validateTrustRequest>>({});
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const set = (k: keyof TrustRequestIn) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));

  async function submit(e: { preventDefault(): void }) {
    e.preventDefault();
    const v = validateTrustRequest(f);
    setErrs(v);
    if (Object.keys(v).length > 0) return;
    setBusy(true);
    setError(null);
    try {
      setDone((await sendTrustRequest(f)).message);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  if (done) return <p role="status" className="rounded-md bg-success-soft px-3 py-2 text-sm text-success">{done}</p>;
  return (
    <form onSubmit={submit} noValidate aria-label="Request the filled-in questionnaire" className="grid gap-3 md:grid-cols-2">
      <Field label="Your name" hint={errs.name}><Input name="name" maxLength={120} value={f.name} onChange={set("name")} autoComplete="name" aria-invalid={!!errs.name} /></Field>
      <Field label="Company" hint={errs.company}><Input name="company" maxLength={160} value={f.company} onChange={set("company")} autoComplete="organization" aria-invalid={!!errs.company} /></Field>
      <Field label="Work email" hint={errs.email}><Input name="email" type="email" maxLength={254} value={f.email} onChange={set("email")} autoComplete="email" aria-invalid={!!errs.email} /></Field>
      <Field label="Which questionnaire? (optional)" hint={errs.note ?? "For example SIG Lite, or your own form"}><Input name="note" maxLength={1000} value={f.note} onChange={set("note")} aria-invalid={!!errs.note} /></Field>
      <div aria-hidden className="hidden"><label>Website<input tabIndex={-1} autoComplete="off" name="website" value={f.website} onChange={set("website")} /></label></div>
      <div className="md:col-span-2">
        {error != null && <ErrorNotice error={error} className="mb-2" />}
        <Button type="submit" variant="primary" disabled={busy}>{busy ? "Sending…" : "Request the questionnaire"}</Button>
      </div>
    </form>
  );
}

export function TrustPage() {
  return (
    <main data-bare-page className="mx-auto w-full max-w-5xl space-y-6 px-4 py-8"><BarePage />
      <header>
        <h1 className="text-2xl font-semibold text-ink">Trust and security</h1>
        <p className="mt-2 max-w-3xl text-ink-muted">What plant IT and OT security teams ask before a pilot, answered with the code or config that makes each answer true. If a statement and the code disagree, the code wins and this page has a bug: tell us.</p>
      </header>

      <Card>
        <CardHeader title="The short version" />
        <div className="grid gap-px bg-line md:grid-cols-2">
          {SUMMARY.map((s) => (
            <section key={s.title} className="bg-surface px-4 py-3">
              <h3 className="text-sm font-semibold text-ink">{s.title}</h3>
              <p className="mt-1 text-sm text-ink-muted">{s.text}</p>
              <a className="mt-1 inline-block text-xs text-accent-strong underline" href={`/trust-pack/${s.doc}`}>Read the detail</a>
            </section>
          ))}
        </div>
      </Card>

      <CompanyRetention />

      <Card>
        <CardHeader title="Sub-processors" subtitle={ON_SITE_NOTE} />
        <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Sub-processors table">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Sub-processors, what they do, which data and where</caption>
            <thead className="text-xs text-ink-muted"><tr><th scope="col" className="px-4 py-2">Sub-processor</th><th scope="col" className="px-4 py-2">Purpose</th><th scope="col" className="px-4 py-2">Data</th><th scope="col" className="px-4 py-2">Region</th></tr></thead>
            <tbody className="divide-y divide-line">
              {SUB_PROCESSORS.map((s) => (
                <tr key={s.name}><th scope="row" className="px-4 py-2 font-medium text-ink">{s.name}</th><td className="px-4 py-2 text-ink-muted">{s.purpose}</td><td className="px-4 py-2 text-ink-muted">{s.data}</td><td className="px-4 py-2 text-ink-muted">{s.region}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card>
        <CardHeader title="Download the security pack" subtitle="Plain documents, each pointing at the code or configuration behind it." />
        <ul className="divide-y divide-line">
          {[...PACK, PREFLIGHT].map((p) => (
            <li key={p.file} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2">
              <a className="text-sm font-medium text-accent-strong underline" href={`/trust-pack/${p.file}`} download>{p.title}</a>
              <span className="text-sm text-ink-muted">{p.about}</span>
            </li>
          ))}
        </ul>
      </Card>

      <Card>
        <CardHeader title="The filled-in questionnaire" subtitle="About 30 prefilled answers in SIG Lite style, each with its evidence. Tell us who you are and we will send it within two business days." />
        <div className="px-4 py-4"><RequestForm /></div>
      </Card>
    </main>
  );
}
