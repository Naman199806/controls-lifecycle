import { ErrorBoundary } from "@/components/ui/error-boundary";
import { SetupView } from "@/features/person-onboarding/setup-view";

/** /welcome/setup: invites, change requests, champions and department templates (brief 228). */
export default function WelcomeSetupPage() {
  return (
    <ErrorBoundary>
      <SetupView />
    </ErrorBoundary>
  );
}
