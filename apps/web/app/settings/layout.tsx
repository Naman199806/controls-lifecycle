import Link from "next/link";

export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="space-y-3">
      <nav aria-label="Settings" className="flex gap-4 border-b border-slate-300 pb-2">
        <Link href="/settings/team" className="text-sky-800 hover:underline">Team</Link>
        <Link href="/settings/api-keys" className="text-sky-800 hover:underline">API keys</Link>
      </nav>
      {children}
    </div>
  );
}
