/** Portfolio client (brief 301). Read-only toward plant systems; offline it runs on ./mock. */
import { API_CONFIGURED, api, createClient } from "../../lib/api";
import { toCsv } from "./logic";
import { samplePortfolio } from "./mock";
import type { Filters, Portfolio } from "./types";

const pause = () => new Promise((r) => setTimeout(r, 120));
const query = (f: Filters) => `weeks=${f.weeks}${f.plant ? `&plant=${encodeURIComponent(f.plant)}` : ""}`;

export async function getPortfolio(f: Filters): Promise<Portfolio> {
  if (!API_CONFIGURED) { await pause(); return samplePortfolio(f.weeks); }
  return api.get<Portfolio>(`/portfolio?${query(f)}`);
}

function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** The server's file, kept as bytes (the shared client parses JSON, so it gets a stub body on success). */
async function fetchFile(path: string): Promise<Blob | null> {
  let blob: Blob | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
  });
  await client.get(path);
  return blob;
}

/** Download the view as CSV. Offline the CSV is built from the sample. True when a file was saved. */
export async function exportCsv(f: Filters): Promise<boolean> {
  const name = `portfolio-${f.weeks}-weeks.csv`;
  if (!API_CONFIGURED) { save(new Blob([toCsv(samplePortfolio(f.weeks))], { type: "text/csv" }), name); return true; }
  const blob = await fetchFile(`/portfolio/export.csv?${query(f)}`);
  if (!blob) return false;
  save(blob, name);
  return true;
}

/** Download the one-page PDF. False offline: there is no PDF renderer without the API. */
export async function exportPdf(f: Filters): Promise<boolean> {
  if (!API_CONFIGURED) return false;
  const blob = await fetchFile(`/portfolio/export.pdf?${query(f)}`);
  if (!blob) return false;
  save(blob, `portfolio-${f.weeks}-weeks.pdf`);
  return true;
}
