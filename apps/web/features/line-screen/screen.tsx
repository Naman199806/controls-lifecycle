"use client";
/**
 * The line-side screen (brief 251) for a TV or tablet: big andon stripe, shift output against plan, downtime this shift,
 * the current stop with a timer and its reason, and the next changeover. Readable from 5 m (main numbers 72 px and up),
 * refreshes by itself, drifts a few pixels every 10 minutes against burn-in. Read-only and kiosk: no buttons, no links,
 * no navigation. Status is shape and word as well as colour.
 */
import { BarePage } from "@/components/shell/bare-page";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { StatusMark } from "../floor/glove-ui";
import { makeSnapshot, reconnectDelay, shouldReload } from "../offline/device";
import { loadSnapshot, saveSnapshot } from "../offline/store";
import { getScreen, isSampleMode } from "./api";
import { ANDON_WORD, andonStatus, clockText, currentStop, driftOffset, isStale, openDowntimeMinutes, planPct, REFRESH_MS, timerText, tokenFrom, type ScreenData } from "./logic";

const STRIPE = { ok: "bg-success", warn: "bg-[#8a5a00]", stop: "bg-danger", offline: "bg-ink-muted" } as const;
const TOKEN_KEY = (line: string) => `racklore.screen.token.v1:${line}`;

function Tile({ label, value, unit, sub, testid }: { label: string; value: string; unit?: string; sub?: string; testid: string }) {
  return (
    <section aria-label={label} data-testid={testid} className="rounded-2xl border-2 border-white/30 bg-white/5 p-6">
      <h2 className="text-[28px] font-semibold text-white/80">{label}</h2>
      <p className="measure mt-2 text-[96px] font-bold leading-none text-white" data-main-number>{value}{unit && <span className="ml-3 text-[40px] font-semibold text-white/80">{unit}</span>}</p>
      {sub && <p className="mt-3 text-[28px] text-white/80">{sub}</p>}
    </section>
  );
}

/** Pure view of one frame, so a test or a screenshot can render it without a server. */
export function ScreenView({ data, now, stale, offsetPx }: { data: ScreenData; now: Date; stale: boolean; offsetPx: { x: number; y: number } }) {
  const machines = data.line.machines;
  const status = stale ? "offline" : andonStatus(machines);
  const stop = currentStop(machines);
  const shift = data.shift;
  const down = openDowntimeMinutes(machines, now);
  const co = shift?.next_changeover ?? null;
  return (
    <main data-bare-page data-testid="line-screen" data-status={status} className="min-h-screen overflow-hidden bg-sidebar text-white"><BarePage />
      <div className="screen-drift p-8" style={{ transform: `translate(${offsetPx.x}px, ${offsetPx.y}px)` }}>
        <header className="flex items-baseline justify-between gap-6 text-[32px]">
          <h1 className="font-bold">{data.line.line_name}</h1>
          <p className="measure text-white/80" data-testid="screen-clock">{clockText(now)}{data.sample ? " · sample data" : ""}</p>
        </header>
        <div role="status" aria-live="polite" data-testid="andon-stripe" className={`mt-6 flex items-center justify-between rounded-2xl px-10 py-8 text-white ${STRIPE[status]}`}>
          <StatusMark status={status} label={ANDON_WORD[status]} className="text-[120px] font-black leading-none" />
          {stale && <span className="text-[32px] font-semibold">Showing data from {clockText(new Date(data.line.fetched_at))}</span>}
        </div>
        <div className="mt-6 grid grid-cols-3 gap-6">
          {shift ? <Tile testid="tile-output" label="Output this shift" value={String(shift.output)} unit={`of ${shift.plan}`} sub={`${planPct(shift.output, shift.plan)}% of plan`} />
            : <Tile testid="tile-output" label="Output this shift" value="n/a" sub="Not available on this screen yet" />}
          <Tile testid="tile-downtime" label="Down this shift" value={String(down)} unit="min" sub={down ? "From the stops open now" : "No open stops"} />
          {co ? <Tile testid="tile-changeover" label="Next changeover" value={clockText(new Date(co.at))} sub={`${co.from_product} to ${co.to_product}`} />
            : <Tile testid="tile-changeover" label="Next changeover" value="none" sub={shift ? "Nothing planned" : "Not available on this screen yet"} />}
        </div>
        <section aria-label="Current stop" data-testid="current-stop" className="mt-6 rounded-2xl border-2 border-white/30 bg-white/5 p-6">
          {stop && stop.top_started_at ? (
            <div className="flex items-center justify-between gap-8">
              <div className="min-w-0">
                <h2 className="text-[28px] font-semibold text-white/80">Current stop · {stop.name}</h2>
                <p className="mt-2 text-[56px] font-bold leading-tight">{stop.top_code ? `${stop.top_code} · ` : ""}{stop.top_title}</p>
                <p className="mt-1 text-[28px] text-white/80">Reason: {stop.top_title ?? "not given yet"}</p>
              </div>
              <p className="measure text-[120px] font-bold leading-none" data-testid="stop-timer">{timerText(stop.top_started_at, now)}</p>
            </div>
          ) : (
            <p className="text-[56px] font-bold">No stop. Line is running.</p>
          )}
        </section>
      </div>
    </main>
  );
}

function Screen({ lineId }: { lineId: string }) {
  const search = useSearchParams();
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [data, setData] = useState<ScreenData | null>(null);
  const [fetchedAt, setFetchedAt] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [now, setNow] = useState(() => new Date());
  const fromUrl = tokenFrom(search ? `?${search.toString()}` : "");

  // Sign in with the screen token: from the link once, then remembered on this screen and taken out of the address bar.
  useEffect(() => {
    let t = fromUrl;
    try {
      if (t) { window.localStorage.setItem(TOKEN_KEY(lineId), t); window.history.replaceState(null, "", window.location.pathname); }
      else t = window.localStorage.getItem(TOKEN_KEY(lineId));
    } catch { /* not remembered */ }
    // The saved token is only known after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setToken(t ?? (isSampleMode() ? "emb_sample_mode_token" : null));
  }, [fromUrl, lineId]);

  // Kiosk (brief 294): the last frame is kept on the device, so a TV that restarts with no Wi-Fi shows it, marked stale with its
  // time, instead of a blank. It retries on its own with a growing pause, at once when the network is back, and reloads
  // itself after a long gap so a new app version is picked up. It never signs out, because it never signed in.
  const snapKey = `screen:${lineId}`;
  useEffect(() => {
    let live = true;
    void loadSnapshot<ScreenData>(snapKey).then((s) => {
      if (!live || !s) return;
      setData((d) => d ?? s.data);
      setFetchedAt((t) => t ?? Date.parse(s.savedAt));
    });
    return () => { live = false; };
  }, [snapKey]);

  useEffect(() => {
    if (!token) return;
    let live = true;
    let failures = 0;
    let timer: number | undefined;
    let offlineSince: number | null = navigator.onLine === false ? Date.now() : null;
    const run = async () => {
      window.clearTimeout(timer);
      try {
        const d = await getScreen(lineId, token);
        if (!live) return;
        failures = 0; offlineSince = null;
        setData(d); setFetchedAt(Date.now()); setError(null);
        void saveSnapshot(snapKey, makeSnapshot(d)).catch(() => undefined);
      } catch (e) {
        if (!live) return;
        failures++; offlineSince ??= Date.now();
        setError(e);
      }
      if (live) timer = window.setTimeout(() => { void run(); }, failures ? reconnectDelay(failures) : REFRESH_MS);
    };
    const down = () => { offlineSince ??= Date.now(); };
    const up = () => { if (shouldReload(offlineSince, Date.now())) window.location.reload(); else void run(); };
    window.addEventListener("offline", down);
    window.addEventListener("online", up);
    void run();
    let lock: { release(): Promise<void> } | null = null;
    const keepAwake = () => { (navigator as unknown as { wakeLock?: { request(t: "screen"): Promise<{ release(): Promise<void> }> } }).wakeLock?.request("screen").then((l) => { lock = l; }, () => undefined); };
    keepAwake();
    document.addEventListener("visibilitychange", keepAwake);
    return () => {
      live = false; window.clearTimeout(timer);
      window.removeEventListener("offline", down); window.removeEventListener("online", up);
      document.removeEventListener("visibilitychange", keepAwake); void lock?.release().catch(() => undefined);
    };
  }, [lineId, token, snapKey]);

  useEffect(() => { const id = window.setInterval(() => setNow(new Date()), 1000); return () => window.clearInterval(id); }, []);
  const offset = useMemo(() => driftOffset(now.getTime()), [now]);

  if (token === undefined) return <main data-bare-page className="min-h-screen bg-sidebar"><BarePage /></main>;
  if (!token) return <Message title="This screen has no token" body="Ask an admin for the screen link for this line (Embed setup, line token)." />;
  if (!data) return error ? <Message title="No signal" body="This screen could not reach Racklore. It keeps trying." /> : <main data-bare-page aria-label="Loading line screen" className="min-h-screen bg-sidebar"><BarePage /></main>;
  return <ScreenView data={data} now={now} stale={isStale(fetchedAt, now.getTime())} offsetPx={offset} />;
}

function Message({ title, body }: { title: string; body: string }) {
  return (
    <main data-bare-page data-testid="line-screen-message" className="flex min-h-screen items-center justify-center bg-sidebar p-10 text-white"><BarePage />
      <div><h1 className="text-[56px] font-bold">{title}</h1><p className="mt-4 text-[32px] text-white/80">{body}</p></div>
    </main>
  );
}

export function LineScreen() {
  const { line } = useParams<{ line: string }>();
  return <Suspense fallback={<main data-bare-page className="min-h-screen bg-sidebar"><BarePage /></main>}><Screen lineId={line} /></Suspense>;
}
