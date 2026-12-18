/** Report schedules client (brief 244). Offline (no API configured) it runs on the sample in ./mock. */
import { API_CONFIGURED, api, createClient } from "@/lib/api";
import {
  sampleDefaults, sampleDeleteDefault, sampleLink, samplePack, sampleRetry, sampleSchedules, sampleSends, sampleSetDefault, sampleStatus, sampleSubscribe,
} from "./mock";
import type { DefaultSub, LinkInfo, NewDefault, NewSubscription, PackDoc, PackKey, Schedules, Send, SubStatus, Subscription } from "./types";

const base = "/report-schedules";
const enc = encodeURIComponent;

export const getSchedules = () => (API_CONFIGURED ? api.get<Schedules>(base) : sampleSchedules());
export const subscribe = (body: NewSubscription) => (API_CONFIGURED ? api.put<Subscription>(`${base}/subscriptions`, { body }) : sampleSubscribe(body));
export const setSubscriptionStatus = (id: string, status: SubStatus) =>
  API_CONFIGURED ? api.post<Subscription>(`${base}/subscriptions/${enc(id)}`, { body: { status } }) : sampleStatus(id, status);
export const getPreview = (pack: PackKey) => (API_CONFIGURED ? api.get<PackDoc>(`${base}/preview`, { query: { pack } }) : samplePack(pack));
export const listSends = async (everyone = false) =>
  API_CONFIGURED ? (await api.get<{ sends: Send[] }>(`${base}/sends`, { query: { everyone: everyone || undefined } })).sends : sampleSends();
export const retrySend = (id: string) => (API_CONFIGURED ? api.post<Send>(`${base}/sends/${enc(id)}/retry`) : sampleRetry(id));
export const listDefaults = async () => (API_CONFIGURED ? (await api.get<{ defaults: DefaultSub[] }>(`${base}/defaults`)).defaults : sampleDefaults());
export const setDefault = (body: NewDefault) => (API_CONFIGURED ? api.put<DefaultSub>(`${base}/defaults`, { body }) : sampleSetDefault(body));
export const deleteDefault = (id: string) => (API_CONFIGURED ? api.delete(`${base}/defaults/${enc(id)}`) : sampleDeleteDefault(id));

/** The pack as a PDF, opened in a new tab (the file is fetched with the signed-in client, so it needs no link). */
export async function openPreviewPdf(pack: PackKey): Promise<void> {
  if (!API_CONFIGURED) return;
  let blob: Blob | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 60_000,
  });
  await client.get(`${base}/preview`, { query: { pack, format: "pdf" } });
  if (blob) {
    const url = URL.createObjectURL(blob);
    window.open(url, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }
}

// The links in a message: no sign-in. Opening one changes nothing; the button does.
export const previewLink = (token: string) =>
  API_CONFIGURED ? api.get<LinkInfo>("/public/report-schedules/link", { query: { token } }) : sampleLink(token);
export const applyLink = async (token: string): Promise<LinkInfo> =>
  API_CONFIGURED ? api.post<LinkInfo>("/public/report-schedules/link", { body: { token } }) : { ...(await sampleLink(token)), done: true };
