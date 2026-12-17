"use client";
/** The chart, read-only, for Me > My team and department pages (brief 247). It shows what the server lets this person see
 *  (can_see), optionally only one department. Mount it with `<MyOrgChart />` or `<MyOrgChart departmentKey="quality" />`. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton } from "@/features/tenants/settings-ui";
import { getOrg } from "./api";
import { OrgChart } from "./org-chart";

export function MyOrgChart({ departmentKey }: { departmentKey?: string }) {
  const { data, error, reload } = useLoad(getOrg, []);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <ListSkeleton rows={4} label="Loading the org chart" />;
  const dept = departmentKey ? data.departments.find((d) => d.key === departmentKey) : undefined;
  const positions = dept ? data.positions.filter((p) => p.department_id === dept.id) : data.positions;
  return <OrgChart view={{ ...data, positions }} canEdit={false} onChanged={reload} />;
}
