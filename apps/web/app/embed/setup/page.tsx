"use client";
/** /embed/setup?machine_id=|line_id=: panel links and the Teams / Slack bot (needs a login, unlike the panels). */
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { EmbedSetup } from "@/features/embed/setup";

function Setup() {
  const search = useSearchParams();
  const line = search?.get("line_id");
  return <EmbedSetup scope={line ? "line" : "machine"} target={line ?? search?.get("machine_id") ?? ""} />;
}

export default function EmbedSetupPage() {
  return <Suspense fallback={null}><Setup /></Suspense>;
}
