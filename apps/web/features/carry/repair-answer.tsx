"use client";
/** "Is this a lasting fix or temporary?" (brief 359). One tap, not required; nothing tapped reads "not said", never
 *  fixed. With no signal the tap waits on the device, as the fix card's entries do. */
import { useState } from "react";
import { Badge, Button } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { useT } from "@/lib/i18n/use-locale";
import { useYourName } from "../machine-record/use-your-name";
import { queueOffline, useOfflineHandler, useOfflineQueue } from "../offline/device-queue";
import { isRetryable, makeItem } from "../offline/queue";
import { useLoad } from "../plants/use-load";
import { answerRepair, getRepairState } from "./api";
import { answerKey } from "./logic";
import type { Answer, SourceKind } from "./types";

interface Queued { kind: SourceKind; id: string; answer: Answer; name: string }

export function RepairAnswer({ kind, id, answer, onChange }: {
  kind: SourceKind; id: string;
  /** Known already by the page around it; left out, it is read here. */
  answer?: Answer | null;
  onChange?: () => void;
}) {
  const { t } = useT();
  const [name] = useYourName();
  const [tapped, setTapped] = useState<Answer | null>(null);
  const [error, setError] = useState<unknown>(null);
  const read = useLoad(() => (answer === undefined ? getRepairState(kind, id) : Promise.resolve(null)), [kind, id, answer]);
  const queue = useOfflineQueue();
  useOfflineHandler("repair_answer", async (item) => {
    const p = item.payload as Queued;
    await answerRepair(p.kind, p.id, p.answer, p.name);
    onChange?.();
  });
  const target = `repair:${kind}:${id}`;
  const waits = queue.items.find((i) => i.target === target);
  const now = tapped ?? (waits ? (waits.payload as Queued).answer : answer !== undefined ? answer : read.data?.answer ?? null);

  async function say(a: Answer) {
    setError(null);
    try {
      await answerRepair(kind, id, a, name);
      setTapped(a);
      onChange?.();
    } catch (e) {
      if (!isRetryable(e)) { setError(e); return; }
      await queueOffline(makeItem({ kind: "repair_answer", target, label: t(`carry.${a}`), payload: { kind, id, answer: a, name } satisfies Queued }));
      setTapped(a);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm print:hidden" data-repair-answer={target}>
      <Badge tone={now === "temporary" ? "danger" : "neutral"}>{t(answerKey(now, false))}</Badge>
      {now !== "temporary" && (
        <>
          {now === null && <span className="text-ink-muted">{t("carry.ask")}</span>}
          {now === null && <Button className="min-h-11" onClick={() => void say("lasting")}>{t("carry.lasting")}</Button>}
          <Button className="min-h-11" onClick={() => void say("temporary")}>{t("carry.temporary")}</Button>
        </>
      )}
      {waits && <span role="status" className="text-ink-muted">{waits.status === "waiting" ? t("fixit.waiting") : waits.message}</span>}
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}
