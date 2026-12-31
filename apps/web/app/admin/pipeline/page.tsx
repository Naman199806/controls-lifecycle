import { PipelineView } from "@/features/pipeline/pipeline-view";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function PipelineAdminPage() {
  return <MayRead read="/admin/pipeline/summary" otherwise={<NotForYou why="staff" />}><PipelineView /></MayRead>;
}
