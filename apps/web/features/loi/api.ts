/** Design-partner LOI calls (brief 135). Platform admins only (scope `admin`). Offline (no API configured) they run
 *  on ./mock. Nothing here sends email: the API prepares the text and the PDF, the founder sends them. */
import { API_CONFIGURED, ApiError, api, createClient } from "@/lib/api";
import { fetchAll } from "@/lib/api/paginate";
import { MOCK_OPTIONS, mockCreate, mockEmail, mockLois, mockSend, mockSummary, mockUpdate } from "./mock";
import type { Loi, LoiEmail, LoiIn, LoiOptions, LoiSent, LoiSummary } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function getLoiOptions(): Promise<LoiOptions> {
  if (!API_CONFIGURED) { await pause(80); return MOCK_OPTIONS; }
  return api.get<LoiOptions>("/admin/lois/options");
}

export async function listLois(): Promise<Loi[]> {
  if (!API_CONFIGURED) { await pause(250); return mockLois(); }
  return fetchAll<Loi>((p, o) => api.get(p, o), "/admin/lois", 200);
}

export async function getLoiSummary(): Promise<LoiSummary> {
  if (!API_CONFIGURED) { await pause(150); return mockSummary(); }
  return api.get<LoiSummary>("/admin/lois/summary");
}

export async function createLoi(body: LoiIn): Promise<Loi> {
  if (!API_CONFIGURED) { await pause(200); return mockCreate(body); }
  return api.post<Loi>("/admin/lois", { body });
}

export async function updateLoi(id: string, body: LoiIn): Promise<Loi> {
  if (!API_CONFIGURED) { await pause(200); return mockUpdate(id, body); }
  return api.put<Loi>(`/admin/lois/${enc(id)}`, { body });
}

export async function saveLoiNotes(id: string, notes: string | null): Promise<Loi> {
  if (!API_CONFIGURED) { await pause(120); return mockUpdate(id, { notes }); }
  return api.put<Loi>(`/admin/lois/${enc(id)}/notes`, { body: { notes } });
}

/** Mark sent: the API makes the plant's link and returns the email text to copy. */
export async function sendLoi(id: string): Promise<LoiSent> {
  if (!API_CONFIGURED) { await pause(200); const loi = mockSend(id); return { loi, email: mockEmail(loi), sent_by_racklore: false }; }
  return api.post<LoiSent>(`/admin/lois/${enc(id)}/send`);
}

export async function getLoiEmail(l: Loi): Promise<LoiEmail> {
  if (!API_CONFIGURED) { await pause(100); return mockEmail(l); }
  return api.get<LoiEmail>(`/admin/lois/${enc(l.id)}/email`);
}

export async function markLoiSigned(id: string, signedFileRef: string, signedOn: string): Promise<Loi> {
  if (!API_CONFIGURED) {
    await pause(150);
    return mockUpdate(id, { status: "signed", signed_file_ref: signedFileRef, signed_on: signedOn, needs_reminder: false });
  }
  return api.post<Loi>(`/admin/lois/${enc(id)}/signed`, { body: { signed_file_ref: signedFileRef, signed_on: signedOn } });
}

export async function markLoi(id: string, status: "declined" | "expired"): Promise<Loi> {
  if (!API_CONFIGURED) { await pause(150); return mockUpdate(id, { status, needs_reminder: false, link: null }); }
  return api.post<Loi>(`/admin/lois/${enc(id)}/${status}`);
}

export async function newLoiLink(id: string): Promise<Loi> {
  if (!API_CONFIGURED) { await pause(120); return mockUpdate(id, { link: "/public/loi/sample-new" }); }
  return api.post<Loi>(`/admin/lois/${enc(id)}/link`);
}

export async function stopLoiLink(id: string): Promise<Loi> {
  if (!API_CONFIGURED) { await pause(120); return mockUpdate(id, { link: null, link_expires_at: null }); }
  return api.delete<Loi>(`/admin/lois/${enc(id)}/link`);
}

/** The letter as a file, through the shared client (auth and request id headers), then a browser download. */
export async function downloadLoi(id: string, kind: "pdf" | "docx"): Promise<string> {
  if (!API_CONFIGURED) {
    await pause(100);
    throw new ApiError("OFFLINE", "Sample data: the PDF and Word file are built by the API. Connect the app to download.", 0, null);
  }
  let blob: Blob | null = null;
  let disposition: string | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      disposition = res.headers.get("Content-Disposition");
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
  });
  await client.get(`/admin/lois/${enc(id)}/${kind}`);
  if (!blob) throw new ApiError("NOT_FOUND", "Nothing to download", 404, null);
  const name = /filename="([^"]+)"/.exec(disposition ?? "")?.[1] ?? `LOI.${kind}`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return name;
}
