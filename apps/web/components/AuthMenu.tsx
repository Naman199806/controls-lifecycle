"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useAuth } from "@/lib/auth/auth-provider";
import { useShellT } from "@/lib/i18n/shell";
import { Icon } from "./shell/icons";

/** Account menu at the bottom of the sidebar: signed-in email + sign out, a sign-in link, or the demo-mode user. */
export default function AuthMenu() {
  const { enabled, user, ready, signOut } = useAuth();
  const [open, setOpen] = useState(false);
  const { t } = useShellT();
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);

  if (enabled && !ready) return <div className="h-12" />;
  if (enabled && !user) {
    return (
      <div className="px-3">
        <Link href="/login" className="flex h-10 items-center justify-center rounded-md border border-white/15 text-sm font-medium text-white hover:bg-sidebar-active">
          {t("shell.sign_in")}
        </Link>
      </div>
    );
  }

  const name = enabled ? user!.email ?? t("shell.signed_in") : t("shell.demo_user");
  const sub = t(enabled ? "shell.signed_in" : "shell.demo_mode");
  return (
    <div ref={box} className="relative px-3">
      {open && (
        <div role="menu" className="absolute inset-x-3 bottom-full mb-2 rounded-lg border border-line bg-surface p-1 text-sm text-ink shadow-pop">
          <div className="px-3 py-2 text-xs text-ink-muted">
            {enabled ? <>{t("shell.signed_in_as")} <span className="break-all text-ink">{name}</span></> : t("shell.demo_note")}
          </div>
          <Link role="menuitem" href="/settings/team" onClick={() => setOpen(false)} className="block rounded-md px-3 py-2 hover:bg-surface-sunken">{t("shell.team_settings")}</Link>
          {enabled
            ? <button role="menuitem" type="button" onClick={() => { setOpen(false); void signOut(); }} className="block w-full rounded-md px-3 py-2 text-left hover:bg-surface-sunken">{t("shell.sign_out")}</button>
            : <Link role="menuitem" href="/login" onClick={() => setOpen(false)} className="block rounded-md px-3 py-2 hover:bg-surface-sunken">{t("shell.view_sign_in")}</Link>}
        </div>
      )}
      <button type="button" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2.5 rounded-md px-2 py-2 text-left hover:bg-sidebar-active">
        <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-full bg-sidebar-active text-xs font-semibold text-white ring-1 ring-white/10">
          {name.slice(0, 1).toUpperCase()}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm text-white">{name}</span>
          <span className="block truncate text-xs text-sidebar-ink/80">{sub}</span>
        </span>
        <Icon name="chevron" className="size-4 shrink-0 text-sidebar-ink" />
      </button>
    </div>
  );
}
