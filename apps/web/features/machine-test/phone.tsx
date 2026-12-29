"use client";
/** At the machine, on a phone: big buttons for what a person can see. A tap that does not get through is kept and sent
 *  again with how long ago it was made. */
import { useState, type FormEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, Input, cx } from "@/components/ui/primitives";
import { useMachineTestT } from "@/lib/i18n/machinetest";
import { sendTap, stopRun, type Report, type TapKind } from "./api";
import { clockTime, counterValue, phoneState, when } from "./logic";

type Pending = { id: string; kind: TapKind; value?: number; made: number };
const BIG = "h-20 w-full text-lg";

/** A version 4 UUID, also over plain http on a plant network, where crypto.randomUUID is not there. */
const newId = () => "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
  (Number(c) ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (Number(c) / 4)))).toString(16));

export function Phone({ report, onChange }: { report: Report; onChange: (r: Report) => void }) {
  const { t, locale } = useMachineTestT();
  const [pending, setPending] = useState<Pending[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [stopping, setStopping] = useState(false);
  const state = phoneState(report.taps);
  const id = report.run.id;

  async function send(queue: Pending[]) {
    setBusy(true); setError(null);
    let left = queue;
    try {
      for (const p of queue) {
        onChange(await sendTap(id, { id: p.id, kind: p.kind, value: p.value, ago_s: Math.min(3600, (Date.now() - p.made) / 1000) }));
        left = left.slice(1);
      }
    } catch (err) { setError(err); } finally { setPending(left); setBusy(false); }
  }
  const tap = (kind: TapKind, value?: number) => send([...pending, { id: newId(), kind, value, made: Date.now() }]);

  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-muted">{t("machinetest.until", { time: when(report.run.ends_at, locale) })}</p>
      {pending.length > 0 && (
        <div role="alert" className="space-y-2 rounded-md border border-line p-3 text-sm">
          <p className="text-ink">{t("machinetest.unsent")}</p>
          {error != null && <ErrorNotice error={error} />}
          <Button className="h-12" disabled={busy} onClick={() => send(pending)}>{t("machinetest.send_again")}</Button>
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Button variant={state.stopped ? "secondary" : "primary"} className={BIG} disabled={busy || state.stopped} onClick={() => tap("stopped")}>
          {t("machinetest.stopped_now")}
        </Button>
        <Button variant={state.stopped ? "primary" : "secondary"} className={BIG} disabled={busy || !state.stopped} onClick={() => tap("running")}>
          {t("machinetest.runs_again")}
        </Button>
      </div>
      <p role="status" className="text-sm font-medium text-ink">{t(state.stopped ? "machinetest.now_stopped" : "machinetest.now_running")}</p>
      <Card className="space-y-4 p-4">
        <Counter label={t("machinetest.counter_start")} saved={state.start} busy={busy} onSave={(v) => tap("counter_start", v)} />
        <Counter label={t("machinetest.counter_end")} saved={state.end} busy={busy} onSave={(v) => tap("counter_end", v)} />
        <p className="text-xs text-ink-muted">{t("machinetest.counter_hint")}</p>
      </Card>
      <Card className="space-y-3 p-4">
        <h3 className="text-sm font-semibold text-ink">{t("machinetest.cable")}</h3>
        <p className="text-sm text-ink-muted">{t("machinetest.cable_ask")}</p>
        {state.cable === "out" ? (
          <>
            <p className="text-sm text-ink">{t("machinetest.cable_is_out", { time: clockTime(state.cableSince!, locale) })}</p>
            <Button variant="primary" className={BIG} disabled={busy} onClick={() => tap("cable_in")}>{t("machinetest.cable_in")}</Button>
          </>
        ) : state.cable === "done" ? <p className="text-sm text-ink">{t("machinetest.cable_done")}</p> : (
          <>
            {state.cable === "skipped" && <p className="text-sm text-ink">{t("machinetest.cable_skipped")}</p>}
            <div className="grid gap-2 sm:grid-cols-2">
              <Button className="min-h-14 w-full" disabled={busy} onClick={() => tap("cable_out")}>{t("machinetest.cable_out")}</Button>
              {state.cable !== "skipped" && <Button className="min-h-14 w-full" disabled={busy} onClick={() => tap("cable_skip")}>{t("machinetest.cable_skip")}</Button>}
            </div>
          </>
        )}
      </Card>
      <div className={cx("flex flex-wrap gap-2")}>
        <Button className="h-12" disabled={busy || report.taps.length === 0} onClick={() => tap("undo")}>{t("machinetest.undo")}</Button>
        <Button className="h-12" disabled={busy} onClick={async () => {
          if (!stopping) return setStopping(true);
          setBusy(true); setError(null);
          try { onChange(await stopRun(id)); } catch (err) { setError(err); } finally { setBusy(false); }
        }}>{t(stopping ? "machinetest.stop_confirm" : "machinetest.stop_test")}</Button>
      </div>
      {error != null && pending.length === 0 && <ErrorNotice error={error} />}
    </div>
  );
}

function Counter({ label, saved, busy, onSave }: { label: string; saved: number | null; busy: boolean; onSave: (v: number) => void }) {
  const { t } = useMachineTestT();
  const [text, setText] = useState("");
  const value = counterValue(text);
  function submit(e: FormEvent) {
    e.preventDefault();
    if (value == null) return;
    onSave(value);
    setText("");
  }
  return (
    <form onSubmit={submit}>
      <label className="block text-sm font-medium text-ink">{label}
        <Input className="mt-1 h-14 w-full text-lg tabular-nums" inputMode="numeric" value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <Button type="submit" className="h-12" disabled={busy || value == null} aria-label={`${t("machinetest.save_reading")}: ${label}`}>{t("machinetest.save_reading")}</Button>
        {saved != null && <span className="text-sm tabular-nums text-ink-muted">{t("machinetest.saved_reading", { n: saved })}</span>}
      </div>
    </form>
  );
}
