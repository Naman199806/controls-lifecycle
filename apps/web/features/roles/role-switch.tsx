"use client";
/** The first-visit role card on Home (brief 173). Changing the role later is the sidebar's Role control (brief 183). */
import { ROLE_HINT, ROLE_LABEL, type Role } from "./logic";
import { useRole } from "./use-role";

/** First visit: one question, three answers. Shown until a role is chosen. */
export function RoleCard() {
  const { chosen, setRole } = useRole();
  if (chosen) return null;
  return (
    <section aria-label="Pick your role" data-role-card-picker className="mx-auto mb-4 max-w-[1400px] rounded-lg border border-accent bg-accent-soft p-4">
      <h2 className="text-base font-semibold text-ink">What do you do here?</h2>
      <p className="mt-0.5 hidden text-sm text-ink-muted sm:block">Home will lead with what you need today. You can change this any time.</p>
      <div className="mt-3 grid grid-cols-3 gap-2">
        {(["manager", "maintenance", "line-owner"] as Role[]).map((r) => (
          <button key={r} type="button" onClick={() => setRole(r)} data-role-pick={r}
            className="min-h-11 rounded-lg border border-line bg-surface p-2 text-left sm:p-3 hover:border-line-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
            <span className="block text-sm font-semibold text-ink">{ROLE_LABEL[r]}</span>
            <span className="hidden text-xs text-ink-muted sm:block">{ROLE_HINT[r]}</span>
          </button>
        ))}
      </div>
    </section>
  );
}
