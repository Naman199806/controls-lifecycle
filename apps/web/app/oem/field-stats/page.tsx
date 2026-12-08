"use client";
import { FieldStatsView } from "@/features/oem/field-stats";
import { WithOrg } from "@/features/oem/org-context";

export default function Page() {
  return <WithOrg>{(m, canWrite) => <FieldStatsView m={m} canWrite={canWrite} />}</WithOrg>;
}
