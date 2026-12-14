import { Suspense } from "react";
import { UnsubscribeView } from "@/features/notifications/unsubscribe-view";

export const metadata = { title: "Stop notifications" };

export default function UnsubscribePage() {
  return <Suspense><UnsubscribeView /></Suspense>;
}
