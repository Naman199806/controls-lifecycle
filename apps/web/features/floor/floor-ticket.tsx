"use client";
/** New ticket with a photo from the phone (brief 205). Always goes through the outbox, so it works with no signal. */
import { useState } from "react";
import { toAttachment } from "../tickets/attachments";
import { ME, usePlaces } from "../tickets/store";
import { PRIORITIES, type Attachment, type Priority } from "../tickets/types";
import { useOutbox } from "./floor-outbox";
import { BigButton } from "./ui";

const field = "min-h-12 w-full rounded-lg border-2 border-ink/60 bg-surface px-3 text-base text-ink focus:border-accent focus:outline-none";

export function FloorNewTicket({ machineId, onDone }: { machineId: string | null; onDone: () => void }) {
  const { add } = useOutbox();
  const places = usePlaces();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [machine, setMachine] = useState(machineId ?? "");
  const [priority, setPriority] = useState<Priority>("normal");
  const [photo, setPhoto] = useState<Attachment | null>(null);
  const [error, setError] = useState("");
  const place = (places.data ?? []).find((p) => p.machine_id === machine);

  async function pick(f: File | undefined) {
    if (!f) return;
    const r = await toAttachment(f, ME, new Date().toISOString());
    if (r.error) setError(r.error); else { setError(""); setPhoto(r.attachment ?? null); }
  }
  function submit() {
    if (!title.trim()) { setError("Give the problem a short title."); return; }
    const at = new Date().toISOString();
    add({ kind: "ticket", id: `${Date.now()}-${Math.random().toString(16).slice(2)}`, at, title: title.trim(), description, ticket_kind: "work_order", priority,
      machine_id: place?.machine_id ?? null, machine_name: place?.machine ?? null, line_id: place?.line_id ?? null, line_name: place?.line ?? null, photo });
    onDone();
  }
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); submit(); }} data-testid="floor-new-ticket">
      <h1 className="text-xl font-bold">New ticket</h1>
      <label className="block space-y-1 text-base font-semibold">What is wrong?
        <input value={title} onChange={(e) => setTitle(e.target.value)} className={field} />
      </label>
      <label className="block space-y-1 text-base font-semibold">Machine
        <select value={machine} onChange={(e) => setMachine(e.target.value)} className={field}>
          <option value="">Not sure / not listed</option>
          {(places.data ?? []).map((p) => <option key={p.machine_id} value={p.machine_id}>{p.machine} · {p.line}</option>)}
        </select>
      </label>
      <label className="block space-y-1 text-base font-semibold">How urgent?
        <select value={priority} onChange={(e) => setPriority(e.target.value as Priority)} className={field}>
          {PRIORITIES.map((p) => <option key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</option>)}
        </select>
      </label>
      <label className="block space-y-1 text-base font-semibold">Details (optional)
        <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={3} className={field} />
      </label>
      <label className="block space-y-1 text-base font-semibold">Photo
        <input type="file" accept="image/*" capture="environment" onChange={(e) => void pick(e.target.files?.[0])} className={field} data-testid="floor-photo" />
      </label>
      {photo && <p className="text-base text-ink-muted">Photo ready: {photo.name}</p>}
      {error && <p role="alert" className="text-base font-semibold text-danger">{error}</p>}
      <div className="flex gap-2"><BigButton type="submit" tone="primary" className="min-h-14">Save ticket</BigButton><BigButton onClick={onDone} className="min-h-14">Cancel</BigButton></div>
    </form>
  );
}
