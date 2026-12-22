"use client";
/** Lineside HMI view: /hmi/{machine_id}?t=<view token>. Outside the app shell (data-bare-page), no login form;
 *  the view token is the only credential and works for this machine only. Refreshes every 5 s. View only. */
import { BarePage } from "@/components/shell/bare-page";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { getHmiView } from "@/features/hmi/api";
import { HmiScreen } from "@/features/hmi/hmi-view";
import { HMI_REFRESH_MS, tokenFrom } from "@/features/hmi/logic";
import { useRefresh } from "@/features/hmi/use-refresh";
import { API_CONFIGURED } from "@/lib/api";

function NoToken() {
  return (
    <main data-bare-page className="fixed inset-0 z-50 flex flex-col items-center justify-center gap-3 bg-sidebar p-8 text-center text-surface"><BarePage />
      <h1 className="text-3xl font-bold">This HMI link has no view token</h1>
      <p className="max-w-xl text-xl text-sidebar-ink">
        Ask an engineer for the HMI link from the machine&apos;s settings in Racklore. The link shows faults and
        answers only; it cannot change anything on the machine.
      </p>
    </main>
  );
}

function HmiPage() {
  const { machineId } = useParams<{ machineId: string }>();
  const search = useSearchParams();
  const token = tokenFrom(search ? `?${search.toString()}` : "") ?? (API_CONFIGURED ? null : "hmi_mock_mode_token");
  const { data, error, updatedAt } = useRefresh(token ? () => getHmiView(machineId, token) : null, HMI_REFRESH_MS);
  if (!token) return <NoToken />;
  return <HmiScreen view={data} updatedAt={updatedAt} error={error} />;
}

export default function Page() {
  return (
    <Suspense fallback={<main data-bare-page className="fixed inset-0 z-50 bg-sidebar"><BarePage /></main>}>
      <HmiPage />
    </Suspense>
  );
}
