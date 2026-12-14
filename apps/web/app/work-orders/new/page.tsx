import { Suspense } from "react";
import { RedirectToTickets } from "@/features/tickets/redirect";

export default function NewWorkOrderPage() {
  return <Suspense fallback={null}><RedirectToTickets path="/tickets/new" /></Suspense>;
}
