import { PartnersView } from "@/features/partners/partners-view";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function PartnersPage() {
  return <MayRead read="/partners" otherwise={<NotForYou why="staff" />}><PartnersView /></MayRead>;
}
