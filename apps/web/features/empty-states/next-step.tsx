"use client";
/** Brief 239: an empty box that says what is missing, why it matters and offers one next action. */
import type { ReactNode } from "react";
import { Button, ButtonLink, EmptyState } from "@/components/ui/primitives";
import { useAccessView } from "@/features/access/store";
import { HelpLink } from "@/features/help";
import { nextStep, STEPS, STEP_HELP, type StepKey } from "./logic";

export function NextStep({ step, title, why, label, href, onAction, allowed, more }: {
  step: StepKey; title: string; why: string;
  /** Overrides for the button: its words, where it goes, or an action on this page. */
  label?: string; href?: string; onAction?: () => void; allowed?: boolean;
  /** A second, read-only way out, shown beside the button. */
  more?: ReactNode;
}) {
  const view = useAccessView();
  const { can, ask } = nextStep(step, view, allowed);
  const words = label ?? STEPS[step].label;
  const button = !can ? null : onAction
    ? <Button variant="primary" onClick={onAction}>{words}</Button>
    : <ButtonLink href={href ?? STEPS[step].href} variant="primary" className="min-h-11 md:min-h-0">{words}</ButtonLink>;
  return (
    <div data-next-step={step}>
      <EmptyState title={title} body={can ? why : `${why} ${ask}`}
        action={<span className="flex flex-wrap justify-center gap-2">{button}{more}<HelpLink route={STEP_HELP[step].route} taskId={STEP_HELP[step].task} /></span>} />
    </div>
  );
}
