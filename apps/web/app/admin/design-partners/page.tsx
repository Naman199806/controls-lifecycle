import { LoiPanel } from "@/features/loi/loi-panel";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function DesignPartnersAdminPage() {
  return <MayRead read="/admin/lois" otherwise={<NotForYou why="staff" />}><LoiPanel /></MayRead>;
}
