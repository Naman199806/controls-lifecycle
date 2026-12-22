"use client";
/** /embed/line/{id}?t=<line embed token>: the line's machines, down machines first, for a Teams tab or CMMS panel. */
import { BarePage } from "@/components/shell/bare-page";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { LinePanel } from "@/features/embed/line-panel";
import { parentOrigin, tokenFrom } from "@/features/embed/logic";
import { PanelMessage } from "@/features/embed/panel-ui";
import { API_CONFIGURED } from "@/lib/api";

function Page() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const token = tokenFrom(search ? `?${search.toString()}` : "") ?? (API_CONFIGURED ? null : "emb_mock_mode_token_0000");
  const [parent, setParent] = useState<string | null | undefined>(undefined);
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { setParent(parentOrigin(window)); }, []);
  if (!token) return <PanelMessage title="This panel link has no token" body="Ask an engineer for the Racklore panel link for this line." />;
  if (parent === undefined) return <main data-bare-page className="min-h-screen bg-canvas"><BarePage /></main>;
  return <LinePanel lineId={id} token={token} parent={parent} />;
}

export default function EmbedLinePage() {
  return <Suspense fallback={<main data-bare-page className="min-h-screen bg-canvas"><BarePage /></main>}><Page /></Suspense>;
}
