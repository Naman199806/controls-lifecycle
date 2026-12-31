import { PilotCommandList } from "@/features/pilot-command/list-view";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function PilotCommandListPage() {
  return <MayRead read="/admin/pilot-command" otherwise={<NotForYou why="staff" />}><PilotCommandList /></MayRead>;
}
