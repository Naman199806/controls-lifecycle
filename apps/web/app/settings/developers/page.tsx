import { DevelopersView } from "@/features/developers/developers-view";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function DevelopersPage() {
  return <MayRead read="/v1/webhooks" otherwise={<NotForYou why="staff" />}><DevelopersView /></MayRead>;
}
