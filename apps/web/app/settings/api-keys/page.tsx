import { ApiKeysView } from "@/features/api-keys/api-keys-view";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function ApiKeysPage() {
  return <MayRead read="/api-keys" otherwise={<NotForYou why="staff" />}><ApiKeysView /></MayRead>;
}
