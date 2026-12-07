import Link from "next/link";
import AuthMenu from "./AuthMenu";
import { TenantSwitcher } from "@/features/tenants/tenant-switcher";

export default function Nav() {
  return (
    <header className="border-b border-slate-300 bg-slate-800 text-slate-100">
      <div className="mx-auto flex max-w-[1300px] items-center gap-6 px-4 py-2 text-sm">
        <span className="font-semibold tracking-wide">Controls Lifecycle</span>
        <Link href="/plants" className="hover:underline">Plants</Link>
        <Link href="/" className="hover:underline">Upload</Link>
        <Link href="/installed-base" className="hover:underline">Installed base</Link>
        <Link href="/capture" className="hover:underline">Capture</Link>
        <Link href="/review" className="hover:underline">Review</Link>
        <Link href="/settings/team" className="hover:underline">Settings</Link>
        <span className="ml-auto flex items-center gap-4">
          <TenantSwitcher />
          <AuthMenu />
        </span>
      </div>
    </header>
  );
}
