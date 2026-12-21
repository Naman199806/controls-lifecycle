import { Line3DPage } from "@/features/line-3d/page3d";

/** /lines/{id}/3d: the line in 3D (brief 312), falling back to the 2D map on a device that cannot draw it. Read-only. */
export default function Page() {
  return <Line3DPage />;
}
