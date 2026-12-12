"use client";
/** The role picker: a first-visit card on Home and a small switch for changing it later (brief 173). */
import { cx } from "@/components/ui/primitives";
import { ROLES, ROLE_HINT, ROLE_LABEL, type Role } from "./logic";
import { useRole } from "./use-role";

export function RoleSwitch({ className }: { className?: string }) {
  const { role, setRole } = useRole();
  return (
    <div role="radiogroup" aria-label="Your role" className={cx("inline-flex rounded-md border border-line bg-surface p-0.5", className)}>
      {ROLES.map((r) => (
        <button key={r} type="button" role="radio" aria-checked={role === r} data-role-option={r} onClick={() => setRole(r)}
          className={cx("min-h-11 rounded px-3 text-sm md:min-h-9", role === r ? "bg-accent text-white" : "text-ink hover:bg-surface-sunken")}>
          {ROLE_LABEL[r]}
        </button>
      ))}
    </div>
  );
}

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
