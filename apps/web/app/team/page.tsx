import { TeamView } from "@/features/my-team/team-view";
import { SetupStatusPanel } from "@/features/person-onboarding/status-panels";

/** /team: my team, and everyone under me (brief 226). */
export default function TeamPage() {
  return (
    <>
      <TeamView />
      <SetupStatusPanel />
    </>
  );
}
