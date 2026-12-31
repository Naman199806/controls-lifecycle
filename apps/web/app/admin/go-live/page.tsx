import { GoLivePanel } from "@/features/go-live/go-live-panel";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function GoLiveAdminPage() {
  return <MayRead read="/admin/doctor" otherwise={<NotForYou why="staff" />}><GoLivePanel /></MayRead>;
}
