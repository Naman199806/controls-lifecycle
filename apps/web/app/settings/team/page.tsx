import { TeamInvitePanel } from "@/features/line-members/team-invite-panel";
import { TeamPersonasPanel } from "@/features/personas/team-panel";

export default function TeamPage() {
  return (
    <div className="space-y-6">
      {/* Brief 190: invite with role and lines, one table with status, resend and revoke. */}
      <TeamInvitePanel />
      {/* Brief 104: persona and line ownership per member. */}
      <TeamPersonasPanel />
    </div>
  );
}
