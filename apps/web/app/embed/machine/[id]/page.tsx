"use client";
/** /embed/machine/{id}?t=<embed token>: the fault-to-fix card for a CMMS side panel, work-order tab, Teams tab or
 *  HMI browser. No login; the token is the only credential (machine or line scope). View only. */
import { BarePage } from "@/components/shell/bare-page";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { MachinePanel } from "@/features/embed/machine-panel";
import { parentOrigin, tokenFrom } from "@/features/embed/logic";
import { PanelMessage } from "@/features/embed/panel-ui";
import { API_CONFIGURED } from "@/lib/api";

function Page() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const token = tokenFrom(search ? `?${search.toString()}` : "") ?? (API_CONFIGURED ? null : "emb_mock_mode_token_0000");
  const [parent, setParent] = useState<string | null | undefined>(undefined);
  // The framing site is only known in the browser.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { setParent(parentOrigin(window)); }, []);
  if (!token) return <PanelMessage title="This panel link has no token" body="Ask an engineer for the Racklore panel link for this machine." />;
  if (parent === undefined) return <main data-bare-page className="min-h-screen bg-canvas"><BarePage /></main>;
  return <MachinePanel machineId={id} token={token} parent={parent} />;
}

export default function EmbedMachinePage() {
  return <Suspense fallback={<main data-bare-page className="min-h-screen bg-canvas"><BarePage /></main>}><Page /></Suspense>;
}
