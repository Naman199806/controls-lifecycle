import { SettingsNav } from "@/features/tenants/settings-nav";

export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-4 md:mb-5">
        <h1 className="text-xl font-semibold tracking-tight text-ink">Settings</h1>
        <p className="mt-1 text-sm text-ink-muted">People, machine access and company details for the active company.</p>
      </div>
      <div className="flex flex-col gap-4 md:flex-row md:gap-6">
        <aside className="md:w-52 md:shrink-0">
          <SettingsNav />
        </aside>
        <div className="min-w-0 flex-1">{children}</div>
      </div>
    </div>
  );
}
