import { Suspense } from "react";
import { PageHeaderHelp } from "@/components/ui/page-header-help";
import { SettingsNav } from "@/features/tenants/settings-nav";

export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-4 md:mb-5">
        <div className="flex items-center justify-between gap-3">
          <h1 className="text-xl font-semibold tracking-tight text-ink">Settings</h1>
          <PageHeaderHelp />
        </div>
        <p className="mt-1 text-sm text-ink-muted">People, machine access and company details for the active company.</p>
      </div>
      <div className="flex flex-col gap-4 lg:flex-row lg:gap-6">
        <aside className="lg:w-52 lg:shrink-0 print:hidden">
          {/* reads the path: on /settings/kpis/[key] that is only known at request time */}
          <Suspense fallback={null}><SettingsNav /></Suspense>
        </aside>
        <div className="min-w-0 flex-1">{children}</div>
      </div>
    </div>
  );
}
