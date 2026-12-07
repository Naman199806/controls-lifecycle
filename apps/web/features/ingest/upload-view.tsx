"use client";
import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { saveResult } from "@/lib/store";
import { MOCK_RESULT } from "@/lib/mock";
import { ingestFile } from "@/lib/api";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import type { JobState } from "@/lib/types";

const EXTS = [".l5x", ".aml", ".csv"];
const INGEST_URL = process.env.NEXT_PUBLIC_INGEST_URL;

export function UploadView() {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function handle(file: File | undefined) {
    if (!file) return;
    setError(null);
    if (!EXTS.some((e) => file.name.toLowerCase().endsWith(e))) {
      setError(`Unsupported file type. Use ${EXTS.join(", ")}.`);
      return;
    }
    setBusy(true);
    setJob(null);
    try {
      saveResult(await ingestFile(file, { onState: setJob }));
      router.push("/installed-base");
    } catch (e) {
      setJob((j) => (j ? "failed" : j));
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-2xl">
      <h1 className="mb-3 text-lg font-semibold">Upload controller file</h1>
      <div
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); handle(e.dataTransfer.files[0]); }}
        onClick={() => input.current?.click()}
        className={`cursor-pointer border-2 border-dashed p-10 text-center ${over ? "border-slate-700 bg-slate-200" : "border-slate-400 bg-white"}`}
      >
        <p className="font-medium">{busy ? "Uploading…" : "Drop a .L5X, .aml or .csv file here, or click to browse"}</p>
        <input ref={input} type="file" accept=".l5x,.aml,.csv" className="hidden" onChange={(e) => handle(e.target.files?.[0])} />
      </div>
      <JobProgress state={job} className="mt-3" />
      {error != null && <ErrorNotice error={error} className="mt-3" />}
      <p className="mt-3 text-slate-600">
        {INGEST_URL ? <>Files are sent to <code>{INGEST_URL}</code>.</> : <>No <code>NEXT_PUBLIC_INGEST_URL</code> set: uploads load the built-in mock controller (Filler_Line3).</>}
      </p>
      <button className="mt-3 border border-slate-400 bg-white px-3 py-1 hover:bg-slate-200" onClick={() => { saveResult(MOCK_RESULT); router.push("/installed-base"); }}>
        Load sample data
      </button>
    </div>
  );
}
