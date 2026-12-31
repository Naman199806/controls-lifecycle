import { PilotsList } from "@/features/pilot-week/pilots-list";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function PilotsAdminPage() {
  return <MayRead read="/admin/pilots" otherwise={<NotForYou why="staff" />}><PilotsList /></MayRead>;
}
