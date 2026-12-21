import { LineMapPage } from "@/features/line-map/map-page";

/** /lines/{id}/map (?kiosk=1 for a floor TV): the live line map (brief 310). Read-only. */
export default function Page() {
  return <LineMapPage />;
}
