import { ErrorBoundary } from "@/components/ui/error-boundary";
import { WelcomeView } from "@/features/person-onboarding/welcome-view";

/** /welcome: each person's first 15 minutes, by department (brief 228). */
export default function WelcomePage() {
  return (
    <ErrorBoundary>
      <WelcomeView />
    </ErrorBoundary>
  );
}
