import { Suspense } from "react";
import { ReportLinkView } from "@/features/report-schedules/link-view";

export const metadata = { title: "Pause or stop a report" };

export default function ReportLinkPage() {
  return <Suspense><ReportLinkView /></Suspense>;
}
