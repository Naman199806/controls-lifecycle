import { PlantDepartmentsView } from "@/features/my-team/department-views";
import { MayRead, NotForYou } from "@/features/access/may-read";

/** /departments: plant leadership's view of every department of a plant (brief 226). */
export default function DepartmentsPage() {
  return <MayRead read="/my-team/departments" otherwise={<NotForYou />}><PlantDepartmentsView /></MayRead>;
}
