"use client";
/** The source note for numbers a page takes over the last `days` days (brief 373). */
import { useState } from "react";
import SourceNote from "./source-note";

export default function RecentSource({ lineId, days }: { lineId: string; days: number }) {
  const [window] = useState(() => {
    const end = Math.ceil(Date.now() / 3_600_000) * 3_600_000;
    return { from: new Date(end - days * 86_400_000).toISOString(), to: new Date(end).toISOString() };
  });
  return <SourceNote lineId={lineId} from={window.from} to={window.to} />;
}
