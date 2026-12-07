"use client";
import { useRef, useState } from "react";
import { isAiNotConfigured, readNameplate } from "@/lib/api";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import type { JobState, NameplateProposal } from "@/lib/types";

const MAX_BYTES = 10 * 1024 * 1024;
const TYPES = ["image/jpeg", "image/png", "image/webp"];
const LOW = 0.6;

const FIELDS: [keyof NameplateProposal, string][] = [
  ["manufacturer", "Manufacturer"], ["catalog_number", "Catalog # (as read)"], ["catalog_number_normalized", "Catalog # (normalized)"],
  ["series", "Series"], ["product_type", "Product type"], ["serial_number", "Serial #"], ["firmware", "Firmware"],
  ["voltage", "Voltage"], ["current", "Current"], ["frequency", "Frequency"], ["date_code", "Date code"],
];

type Draft = Record<string, string>;
interface Added { id: number; fields: Draft }

export function CaptureView() {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [notConfigured, setNotConfigured] = useState(false);
  const [proposal, setProposal] = useState<NameplateProposal | null>(null);
  const [draft, setDraft] = useState<Draft>({});
  const [added, setAdded] = useState<Added[]>([]);
  const [preview, setPreview] = useState<string | null>(null);

  async function handle(file: File | undefined) {
    if (!file) return;
    setError(null);
    setNotConfigured(false);
    if (!TYPES.includes(file.type)) return setError("Unsupported image type. Use JPEG, PNG or WebP.");
    if (file.size > MAX_BYTES) return setError("Image is larger than 10 MB.");
    if (preview) URL.revokeObjectURL(preview);
    setPreview(URL.createObjectURL(file));
    setBusy(true);
    setJob(null);
    try {
      const p = await readNameplate(file, undefined, { onState: setJob });
      setProposal(p);
      setDraft(Object.fromEntries(FIELDS.map(([k]) => [k, (p[k] as string | null) ?? ""])));
    } catch (e) {
      setProposal(null);
      if (isAiNotConfigured(e)) setNotConfigured(true);
      else setError(e);
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  function addToBase() {
    setAdded((a) => [...a, { id: a.length + 1, fields: draft }]);
    setProposal(null);
  }

  return (
    <div className="max-w-3xl">
      <h1 className="mb-3 text-lg font-semibold">Capture nameplate</h1>
      <div className="mb-3 flex items-center gap-3">
        <input ref={input} type="file" accept="image/*" capture="environment" aria-label="Nameplate photo" onChange={(e) => handle(e.target.files?.[0])} />
        {busy && <span className="text-slate-600">Reading nameplate…</span>}
      </div>
      <JobProgress state={job} className="mb-3" />
      {error != null && <ErrorNotice error={error} className="mb-3" />}
      {notConfigured && <p role="status" className="mb-3 border border-slate-300 bg-slate-50 p-2 text-slate-700">AI not configured. Nameplate reading needs an AI provider on the server.</p>}

      {proposal && (
        <section className="border border-slate-300 bg-white">
          <p className="border-b border-amber-300 bg-amber-100 px-2 py-1.5 font-semibold text-amber-900">
            AI proposal - verify before saving
            {proposal.overall_confidence != null && <span className="ml-3 font-normal">Overall confidence {Math.round(proposal.overall_confidence * 100)}%</span>}
          </p>
          <div className="flex flex-col gap-3 p-2 md:flex-row">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            {preview && <img src={preview} alt="Uploaded nameplate" className="max-h-64 self-start border border-slate-300" />}
            <form onSubmit={(e) => { e.preventDefault(); addToBase(); }} className="flex-1">
              <table className="w-full border-collapse">
                <tbody>
                  {FIELDS.map(([k, label]) => {
                    const c = proposal.confidence[k];
                    const low = c != null && c < LOW;
                    const unreadable = proposal.unreadable_fields.includes(k);
                    return (
                      <tr key={k} className={low ? "bg-amber-100" : ""}>
                        <th scope="row" className="py-0.5 pr-2 text-left font-normal text-slate-600"><label htmlFor={`f-${k}`}>{label}</label></th>
                        <td className="py-0.5">
                          <input id={`f-${k}`} value={draft[k] ?? ""} onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))}
                            className={`w-full border px-2 py-0.5 font-mono ${low ? "border-amber-600" : "border-slate-400"}`} />
                        </td>
                        <td className="w-28 pl-2 text-xs">
                          {c != null && <span className={low ? "font-semibold text-amber-900" : "text-slate-600"}>{Math.round(c * 100)}%{low && " LOW"}</span>}
                          {unreadable && <span className="text-slate-500">unreadable</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {proposal.notes.length > 0 && <ul className="mt-2 list-disc pl-5 text-slate-600">{proposal.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
              <button className="mt-3 border border-slate-500 bg-slate-800 px-3 py-1 text-white hover:bg-slate-700">Add to installed base</button>
              <span className="ml-2 text-xs text-slate-500">Client state only; not saved to the server.</span>
            </form>
          </div>
        </section>
      )}

      {added.length > 0 && (
        <section className="mt-4">
          <h2 className="mb-1 font-semibold">Added this session ({added.length})</h2>
          <table className="w-full border-collapse border border-slate-300 bg-white text-left">
            <thead className="bg-slate-200"><tr><th className="px-2 py-1">#</th><th className="px-2 py-1">Catalog #</th><th className="px-2 py-1">Series</th><th className="px-2 py-1">Serial #</th><th className="px-2 py-1">Manufacturer</th></tr></thead>
            <tbody>
              {added.map((a) => (
                <tr key={a.id} className="border-t border-slate-200">
                  <td className="px-2 py-1">{a.id}</td>
                  <td className="px-2 py-1 font-mono">{a.fields.catalog_number_normalized || a.fields.catalog_number || "—"}</td>
                  <td className="px-2 py-1">{a.fields.series || "—"}</td>
                  <td className="px-2 py-1 font-mono">{a.fields.serial_number || "—"}</td>
                  <td className="px-2 py-1">{a.fields.manufacturer || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
