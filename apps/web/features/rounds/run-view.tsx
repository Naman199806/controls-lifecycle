"use client";
/** One round on the phone (brief 218): the checkpoints in order, big OK / Not OK buttons, readings with their limits.
 *  Answers are kept on the phone while you walk, so a reload or a phone call loses nothing. */
import { useEffect, useState } from "react";
import { cx } from "@/components/ui/primitives";
import { useT } from "@/lib/i18n/use-locale";
import { idbStore } from "../floor/idb";
import { newId } from "../floor/logic";
import { BigButton } from "../floor/ui";
import { goodPhoto } from "./api";
import { isAbnormal, limitsLabel, num, problem } from "./logic";
import type { Answer, Checkpoint, Period, QueuedRun, Round } from "./types";
import { SwipeRow } from "../floor/glove-ui";

const FIELD = "w-full min-h-12 rounded-lg border-2 border-ink/60 bg-surface px-3 text-base text-ink focus:border-accent focus:outline-none";
const draftKey = (id: string) => `racklore.rounds.draft.v1.${id}`;
interface Draft { answers: Record<string, Answer>; photos: Record<string, string>; started_at: string; version: number }

function readDraft(round: Round): Draft {
  try {
    const d = JSON.parse(window.localStorage.getItem(draftKey(round.section_id)) ?? "null") as Draft | null;
    if (d && d.version === round.version) return d;
  } catch { /* start again */ }
  return { answers: {}, photos: {}, started_at: new Date().toISOString(), version: round.version };
}

function GoodPhoto({ refId, label }: { refId: string; label: string }) {
  const { t } = useT();
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let live = true, made = "";
    void goodPhoto(refId).then((b) => { if (b && live) { made = URL.createObjectURL(b); setUrl(made); } });
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [refId]);
  if (!url) return <p className="text-sm text-ink-muted">{t("run.photo_missing")}</p>;
  return (
    <figure>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={url} alt={t("run.photo_alt", { label })} className="max-h-48 rounded-lg border-2 border-ink/40" />
      <figcaption className="text-sm text-ink-muted">{t("run.good")}</figcaption>
    </figure>
  );
}

function Choice({ label, on, tone, onClick }: { label: string; on: boolean; tone: "good" | "bad"; onClick: () => void }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick}
      className={cx("min-h-16 flex-1 rounded-lg border-2 px-3 text-lg font-bold focus-visible:outline-3 focus-visible:outline-accent",
        !on ? "border-ink/60 bg-surface text-ink" : tone === "good" ? "border-success bg-success-soft text-success" : "border-danger bg-danger-soft text-danger")}>
      <span aria-hidden="true">{tone === "good" ? "✓ " : "✕ "}</span>{label}
    </button>
  );
}

function Check({ cp, n, answer, hasPhoto, showProblem, set, setPhoto }: {
  cp: Checkpoint; n: number; answer: Answer | undefined; hasPhoto: boolean; showProblem: boolean; set: (a: Answer) => void; setPhoto: (f: File) => void;
}) {
  const { t } = useT();
  const [text, setText] = useState(answer?.value == null ? "" : String(answer.value));
  const bad = !!answer && isAbnormal(cp, answer);
  const why = problem(cp, answer, hasPhoto, t);
  const where = [cp.machine_name, cp.area].filter(Boolean).join(" · ");
  return (
    <li data-testid="checkpoint" id={`cp-${cp.id}`} className={cx("space-y-2 rounded-lg border-2 bg-surface p-3", bad ? "border-danger" : "border-ink/50")}>
      <div>
        {where && <p className="text-sm font-semibold text-ink-muted">{where}</p>}
        <h3 className="text-lg font-bold text-ink">{n}. {cp.label}</h3>
      </div>
      {cp.good_photo && <GoodPhoto refId={cp.good_photo} label={cp.label} />}
      {(cp.type === "ok" || cp.type === "photo") && (
        <SwipeRow hint={t("run.swipe")} onSwipe={(d) => set({ ...answer, result: d === "right" ? "ok" : "not_ok" })}>
          <div className="flex gap-2">
            <Choice label={t("run.ok")} tone="good" on={answer?.result === "ok"} onClick={() => set({ ...answer, result: "ok" })} />
            <Choice label={t("run.not_ok")} tone="bad" on={answer?.result === "not_ok"} onClick={() => set({ ...answer, result: "not_ok" })} />
          </div>
        </SwipeRow>
      )}
      {cp.type === "choice" && (
        <div className="flex flex-wrap gap-2">
          {(cp.choices ?? []).map((c) => <Choice key={c} label={c} tone={(cp.normal ?? []).includes(c) ? "good" : "bad"} on={answer?.choice === c} onClick={() => set({ ...answer, choice: c })} />)}
        </div>
      )}
      {cp.type === "reading" && (
        <label className="block text-base font-semibold text-ink">
          {t("run.reading")} <span className="font-normal text-ink-muted">({limitsLabel(cp, t)})</span>
          <input inputMode="decimal" value={text} className={cx(FIELD, "mt-1 text-xl")}
            onChange={(e) => { setText(e.target.value); set({ ...answer, value: num(e.target.value) }); }} />
        </label>
      )}
      {bad && <p role="status" className="text-base font-semibold text-danger">{t("run.abnormal")}</p>}
      {(bad || cp.type === "photo") && (
        <div className="space-y-2">
          {bad && (
            <label className="block text-base font-semibold text-ink">{t("run.what_wrong")}
              <textarea rows={2} maxLength={500} value={answer?.note ?? ""} className={cx(FIELD, "py-2")} onChange={(e) => set({ ...answer, note: e.target.value })} />
            </label>
          )}
          <label className="flex min-h-12 cursor-pointer items-center justify-center rounded-lg border-2 border-ink/70 bg-surface px-4 text-base font-semibold text-ink focus-within:outline-3 focus-within:outline-accent">
            {t(hasPhoto ? "run.photo_taken" : "run.take_photo")}
            <input type="file" accept="image/png,image/jpeg,image/webp" capture="environment" className="sr-only" aria-label={t("run.photo_for", { label: cp.label })}
              onChange={(e) => { const f = e.target.files?.[0]; if (f) setPhoto(f); }} />
          </label>
        </div>
      )}
      {showProblem && why && <p role="alert" className="text-base font-semibold text-danger">{why}</p>}
    </li>
  );
}

export function RunView({ round, period, scanned, name, onName, onDone }: {
  round: Round; period: Period | null; scanned: boolean; name: string; onName: (n: string) => void; onDone: (run: QueuedRun) => void;
}) {
  const { t } = useT();
  const [draft, setDraft] = useState<Draft>(() => readDraft(round));
  const [tried, setTried] = useState(false);
  useEffect(() => { try { window.localStorage.setItem(draftKey(round.section_id), JSON.stringify(draft)); } catch { /* full */ } }, [draft, round.section_id]);

  const missing = round.checkpoints.find((c) => problem(c, draft.answers[c.id], !!draft.photos[c.id]));
  const done = round.checkpoints.filter((c) => !problem(c, draft.answers[c.id], !!draft.photos[c.id])).length;
  const findings = round.checkpoints.filter((c) => draft.answers[c.id] && isAbnormal(c, draft.answers[c.id])).length;

  const addPhoto = async (cp: string, file: File) => {
    const id = newId();
    await idbStore.putPhoto(id, file).catch(() => undefined);
    setDraft((d) => ({ ...d, photos: { ...d.photos, [cp]: id } }));
  };
  const send = () => {
    if (missing || !name.trim()) {
      setTried(true);
      document.getElementById(missing ? `cp-${missing.id}` : "round-name")?.scrollIntoView({ block: "center" });
      return;
    }
    const answers = Object.fromEntries(round.checkpoints.map((c) => {
      const a = draft.answers[c.id];
      // a note typed before the answer was changed back to normal is not sent
      return [c.id, isAbnormal(c, a) ? a : { result: a.result, value: a.value, choice: a.choice }];
    }));
    try { window.localStorage.removeItem(draftKey(round.section_id)); } catch { /* ignore */ }
    onDone({
      title: round.title, photos: draft.photos, status: "waiting",
      run: {
        client_id: newId(), section_id: round.section_id, version: round.version, your_name: name.trim(), started_at: draft.started_at,
        finished_at: new Date().toISOString(), period_start: period?.start ?? null, scanned, answers,
      },
    });
  };

  return (
    <div className="space-y-3">
      <h2 className="text-xl font-bold">{round.title}</h2>
      <p className="text-base text-ink-muted tabular-nums" data-testid="round-progress">{t("run.progress", { done, n: round.checkpoints.length })}</p>
      <ol className="space-y-3">
        {round.checkpoints.map((cp, i) => (
          <Check key={cp.id} cp={cp} n={i + 1} answer={draft.answers[cp.id]} hasPhoto={!!draft.photos[cp.id]} showProblem={tried}
            set={(a) => setDraft((d) => ({ ...d, answers: { ...d.answers, [cp.id]: a } }))} setPhoto={(f) => void addPhoto(cp.id, f)} />
        ))}
      </ol>
      <label className="block text-base font-semibold text-ink" htmlFor="round-name">{t("run.name")}
        <input id="round-name" value={name} maxLength={120} onChange={(e) => onName(e.target.value)} className={cx(FIELD, "mt-1")} />
      </label>
      {tried && (!!missing || !name.trim()) && <p role="alert" className="text-base font-semibold text-danger">{t("run.finish_first")}</p>}
      <BigButton tone="primary" onClick={send} className="min-h-16 w-full text-xl">
        {findings ? t("run.finish_tickets", { n: findings }) : t("run.finish")}
      </BigButton>
    </div>
  );
}
