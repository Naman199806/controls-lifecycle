"use client";
/** /embed/tablet?t=<line embed token>: make this device a CMMS tablet. Scanned machine labels then open the
 *  Racklore panel for the line instead of the floor app (one label, both). Stored on this device only. */
import { BarePage } from "@/components/shell/bare-page";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { tokenFrom } from "@/features/embed/logic";
import { PanelShell } from "@/features/embed/panel-ui";
import { loadTabletToken, saveTabletToken } from "@/features/embed/tablet";

function Setup() {
  const search = useSearchParams();
  const fresh = tokenFrom(search ? `?${search.toString()}` : "");
  const [saved, setSaved] = useState<string | null>(null);
  useEffect(() => {
    if (fresh) saveTabletToken(fresh);
    // localStorage is only readable after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSaved(loadTabletToken());
  }, [fresh]);
  return (
    <PanelShell label="CMMS tablet setup">
      <h1 className="text-lg font-semibold text-ink">{saved ? "This tablet opens labels as the Racklore panel" : "This tablet opens labels in the floor app"}</h1>
      <p className="text-sm text-ink-muted">
        {saved
          ? "Scanning a machine's QR label on this device shows that machine's view-only panel. Phones keep opening the floor app."
          : "Open the tablet link from Racklore (Where techs work > Panel links, a line link) on this device to switch."}
      </p>
      {saved && (
        <button type="button" onClick={() => { saveTabletToken(null); setSaved(null); }}
          className="min-h-10 rounded-md border border-line-strong bg-surface px-3 text-sm font-medium text-ink hover:bg-surface-sunken">
          Forget on this device
        </button>
      )}
    </PanelShell>
  );
}

export default function TabletPage() {
  return <Suspense fallback={<main data-bare-page className="min-h-screen bg-canvas"><BarePage /></main>}><Setup /></Suspense>;
}
