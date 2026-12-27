"use client";
/** Sparkplug nodes that announced themselves before the collector connected (brief 358): say that we are waiting and
 *  what to do at the plant. The collector only reads; it never asks a node for anything. */
import { useT } from "@/lib/i18n/use-locale";
import { waitingNodes } from "./logic";
import type { Connection } from "./types";

export function WaitingNodes({ c }: { c: Connection }) {
  const { t } = useT();
  const got = waitingNodes(c);
  if (!got) return null;
  return (
    <section className="rounded-lg border border-line-strong bg-surface-sunken px-4 py-3 text-sm" data-testid="waiting-nodes" aria-label={t("waiting_nodes.title")}>
      <h2 className="font-medium text-ink">{t("waiting_nodes.title")}</h2>
      <p className="break-words text-ink">{got.length ? t("waiting_nodes.named", { nodes: got.join(", ") }) : t("waiting_nodes.silent")}</p>
      <p className="mt-1 text-ink-muted">{t("waiting_nodes.do")}</p>
    </section>
  );
}
