import { AiUsagePanel } from "@/features/ai-usage/ai-usage-panel";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function AiUsageSettingsPage() {
  return <MayRead read="/ai-usage" otherwise={<NotForYou why="role" />}><AiUsagePanel /></MayRead>;
}
