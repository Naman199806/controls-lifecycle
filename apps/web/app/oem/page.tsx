"use client";
import { OemDashboard } from "@/features/oem/oem-dashboard";
import { WithOrg } from "@/features/oem/org-context";

export default function Page() {
  return <WithOrg>{(m, canWrite) => <OemDashboard m={m} canWrite={canWrite} />}</WithOrg>;
}
