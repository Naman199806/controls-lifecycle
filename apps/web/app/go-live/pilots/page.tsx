import { PilotHealthPage } from "@/features/go-live/pilot-health-page";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function Page() {
  return <MayRead read="/admin/pilot-health" otherwise={<NotForYou why="staff" />}><PilotHealthPage /></MayRead>;
}
