"use client";
/** One exchange: what was heard, and the reply. A confirm card shows exactly what will be saved, read back, with
 *  big Confirm / Cancel buttons; nothing is saved before Confirm. Answers show their sources; safety notes cite
 *  theirs. AI-understood replies carry "AI suggestion · needs review". */
import Link from "next/link";
import { Badge, Button, CatalogNo, cx } from "@/components/ui/primitives";
import { t } from "./i18n";
import type { MachineRef, VoiceLang, VoiceReply } from "./types";

export type CardState = "pending" | "saving" | "saved" | "cancelled" | "failed";

export function Heard({ text, lang }: { text: string; lang: VoiceLang }) {
  return (
    <div className="flex justify-end">
      <p className="max-w-[85%] rounded-lg rounded-br-sm bg-surface-sunken px-3 py-2 text-sm text-ink">
        <span className="sr-only">{t("youSaid", lang)}: </span>{text}
      </p>
    </div>
  );
}

export function ReplyCard({ reply, lang, cardState, onConfirm, onCancel, onPick }: {
  reply: VoiceReply;
  lang: VoiceLang;
  cardState?: CardState;
  onConfirm?: () => void;
  onCancel?: () => void;
  onPick?: (m: MachineRef) => void;
}) {
  const refused = reply.status === "refused";
  return (
    <article
      aria-live="polite"
      className={cx("rounded-lg border bg-surface px-4 py-3 shadow-card",
        refused ? "border-danger/40" : reply.status === "confirm" ? "border-accent" : "border-line")}
    >
      <div className="mb-2 flex flex-wrap items-center gap-2">
        {refused && <Badge tone="danger">{t("refused", lang)}</Badge>}
        {reply.status === "confirm" && <Badge tone="accent">{t("checkBeforeSave", lang)}</Badge>}
        {reply.machine && (
          <Link href={reply.machine.href} className="text-xs font-medium text-accent-strong underline-offset-2 hover:underline">
            {reply.machine.name}
          </Link>
        )}
        {reply.slots.catalog_number && <CatalogNo>{reply.slots.catalog_number}</CatalogNo>}
        <span className="ml-auto">
          <Badge tone={reply.source === "ai" ? "info" : "neutral"}>{reply.label}</Badge>
        </span>
      </div>

      {reply.status === "confirm" && reply.confirm ? (
        <ConfirmBody reply={reply} lang={lang} state={cardState ?? "pending"} onConfirm={onConfirm} onCancel={onCancel} />
      ) : reply.answer.length > 0 ? (
        <ul className="space-y-2">
          {reply.answer.map((a, i) => (
            <li key={i} className="text-base leading-relaxed text-ink">
              {a.text}
              {(a.source || a.href) && (
                <span className="mt-0.5 block text-xs text-ink-muted">
                  {a.href ? <Link href={a.href} className="underline-offset-2 hover:underline">{a.source ?? a.href}</Link> : a.source}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className={cx("text-base leading-relaxed", refused ? "text-danger" : "text-ink")}>{reply.say}</p>
      )}

      {reply.status === "clarify" && reply.candidates.length > 0 && onPick && (
        <div className="mt-3">
          <p className="mb-2 text-xs font-medium text-ink-muted">{t("pickOne", lang)}</p>
          <div className="flex flex-wrap gap-2">
            {reply.candidates.map((m) => (
              <Button key={m.id} className="h-12 px-4 text-base md:h-11" onClick={() => onPick(m)}>{m.name}</Button>
            ))}
          </div>
        </div>
      )}

      {reply.safety.length > 0 && (
        <div className="mt-3 rounded-md border border-line bg-surface-sunken px-3 py-2" role="note">
          <p className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{t("lotoTitle", lang)}</p>
          {reply.safety.map((s) => (
            <p key={s.key} className="mt-1 text-sm text-ink">{s.text} <span className="text-xs text-ink-muted">({s.source})</span></p>
          ))}
        </div>
      )}

      {reply.links.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-3">
          {reply.links.map((l) => (
            <Link key={l.href} href={l.href} className="inline-flex min-h-10 items-center text-sm font-medium text-accent-strong underline-offset-2 hover:underline">
              {l.label}
            </Link>
          ))}
        </div>
      )}
    </article>
  );
}

function ConfirmBody({ reply, lang, state, onConfirm, onCancel }: {
  reply: VoiceReply; lang: VoiceLang; state: CardState; onConfirm?: () => void; onCancel?: () => void;
}) {
  const card = reply.confirm!;
  return (
    <div>
      <ul className="space-y-1.5">
        {card.lines.map((l, i) => <li key={i} className="text-base leading-relaxed text-ink">{l}</li>)}
      </ul>
      {state === "pending" && (
        <>
          <div className="mt-4 grid grid-cols-2 gap-3">
            <Button variant="primary" className="h-14 text-base md:h-12" onClick={onConfirm}>{t("confirm", lang)}</Button>
            <Button className="h-14 text-base md:h-12" onClick={onCancel}>{t("cancel", lang)}</Button>
          </div>
          <p className="mt-2 text-xs text-ink-muted">{t("sayConfirm", lang)}</p>
        </>
      )}
      {state === "saving" && <p className="mt-3 text-sm text-ink-muted">{t("saving", lang)}</p>}
      {state === "saved" && <p className="mt-3 text-sm font-medium text-success">{t("saved", lang)}</p>}
      {state === "cancelled" && <p className="mt-3 text-sm text-ink-muted">{t("cancelled", lang)}</p>}
    </div>
  );
}
