import { FunnelPanel } from "@/features/adoption-funnel/funnel-panel";
import { ActivationPanel } from "@/features/person-onboarding/status-panels";

export default function AdoptionFunnelAdminPage() {
  return (
    <>
      <FunnelPanel />
      <ActivationPanel />
    </>
  );
}
