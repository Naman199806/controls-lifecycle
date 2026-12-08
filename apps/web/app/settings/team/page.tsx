import { TeamPersonasPanel } from "@/features/personas/team-panel";
import { TeamView } from "@/features/tenants/team-view";

export default function TeamPage() {
  return (
    <div className="space-y-6">
      <TeamView />
      {/* Brief 104: persona and line ownership per member. */}
      <TeamPersonasPanel />
    </div>
  );
}
