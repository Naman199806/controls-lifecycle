import { HealthView } from "@/features/admin-health/health-view";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function AdminHealthPage() {
  return <MayRead read="/admin/health" otherwise={<NotForYou why="staff" />}><HealthView /></MayRead>;
}
