/** Voice services. Asking never writes: POST /lines/{id}/voice only understands and answers. A confirm card's
 *  calls go to the existing incident services (features/incidents/api), and only after the person confirms.
 *  Offline (no API configured) the replies come from ./mock and the incident calls from the incidents mock. */
import { createIncident, logEvent } from "@/features/incidents/api";
import type { NewEvent, NewIncident } from "@/features/incidents/types";
import { api, API_CONFIGURED } from "@/lib/api";
import { allowedCall, runCalls } from "./logic";
import { mockVoice } from "./mock";
import type { ConfirmCard, VoiceReply, VoiceRequest } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function askVoice(lineId: string, req: VoiceRequest): Promise<VoiceReply> {
  const text = req.text.trim();
  if (!API_CONFIGURED) { await pause(450); return mockVoice(lineId, text, req.language); }
  return api.post<VoiceReply>(`/lines/${enc(lineId)}/voice`, {
    body: { text, language: req.language, machine_id: req.machine_id ?? null, use_ai: req.use_ai ?? true },
  });
}

/** Send the card's calls through the incident services. Returns the incident the card wrote to. */
export async function sendConfirm(card: ConfirmCard): Promise<string | null> {
  const { incidentId } = await runCalls(card, async (path, body) => {
    const kind = allowedCall(path);
    if (kind === "open") return { ...(await createIncident(body as unknown as NewIncident)) };
    if (kind === "event") {
      const id = decodeURIComponent(path.split("/")[2]);
      return { ...(await logEvent(id, body as unknown as NewEvent)) };
    }
    throw new Error(`Voice mode cannot call ${path}`);
  });
  return incidentId;
}
