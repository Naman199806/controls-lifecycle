import { ErrorBoundary } from "@/components/ui/error-boundary";
import { OnboardingFlow } from "@/features/onboarding/onboarding-flow";

/** First sign-in: company, first plant + line, first data. Signed-in users with no company land here. */
export default function OnboardingPage() {
  return (
    <ErrorBoundary>
      <OnboardingFlow />
    </ErrorBoundary>
  );
}
