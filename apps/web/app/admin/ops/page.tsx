import { OpsView } from "@/features/ops-status/ops-view";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function AdminOpsPage() {
  return <MayRead read="/admin/ops" otherwise={<NotForYou why="staff" />}><OpsView /></MayRead>;
}
