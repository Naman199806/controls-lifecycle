"use client";
import Link from "next/link";
import { useAuth } from "@/lib/auth/auth-provider";

/** Right side of the nav: signed-in email + sign out, a sign-in link, or a mock-mode badge. */
export default function AuthMenu() {
  const { enabled, user, ready, signOut } = useAuth();
  if (!enabled) return <span className="ml-auto rounded bg-slate-600 px-2 py-0.5 text-xs" title="Supabase env vars unset">Mock mode</span>;
  if (!ready) return <span className="ml-auto" />;
  if (!user) return <Link href="/login" className="ml-auto hover:underline">Sign in</Link>;
  return (
    <span className="ml-auto flex items-center gap-3">
      <span className="text-slate-300">{user.email}</span>
      <button type="button" onClick={signOut} className="hover:underline">Sign out</button>
    </span>
  );
}
