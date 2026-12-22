"use client";
/**
 * The Role control in the sidebar's user area (brief 104, 183): Line owner · Plant manager · Maintenance, and for a
 * line owner their home line. The one place a role is switched; it shapes Home and the sidebar, never what the user may do.
 */
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { loadAllLines, type LineOption } from "@/features/personas/all-lines";
import { landingPath, PERSONAS, type Persona } from "@/features/personas/logic";
import { ROLE_CONTROL_ID } from "@/features/roles/role-control";
import { usePersona } from "@/features/personas/persona-provider";
import { useShellT } from "@/lib/i18n/shell";

const SELECT = "h-10 w-full rounded-md border border-white/10 bg-sidebar-active px-2 text-sm text-white focus:border-accent focus:outline-none md:h-9";

export function PersonaMenu({ onNavigate }: { onNavigate?: () => void }) {
  const { persona, homeLineId, profile, setPersona, setHomeLine } = usePersona();
  const router = useRouter();
  const { t } = useShellT();
  const [lines, setLines] = useState<LineOption[] | null>(null);
  useEffect(() => {
    if (persona !== "engineer") return;
    let live = true;
    loadAllLines().then((l) => { if (live) setLines(l); }, () => { if (live) setLines([]); });
    return () => { live = false; };
  }, [persona]);
  if (!persona) return null;

  const go = async (p: Persona) => {
    await setPersona(p);
    onNavigate?.();
    router.push("/");   // Home is the role's Home (brief 183)
  };
  return (
    <div className="space-y-2 px-3" data-persona={persona}>
      <label className="block">
        <span className="mb-1 block px-1 text-xs font-medium text-sidebar-ink/70">{t("shell.role")}</span>
        <select id={ROLE_CONTROL_ID} data-role-control aria-label={t("shell.role")} value={persona} onChange={(e) => void go(e.target.value as Persona)} className={SELECT}>
          {PERSONAS.map((p) => <option key={p} value={p}>{profile?.persona_source === "default" && p === persona ? t("shell.role_default", { role: t(`shell.role_${p}`) }) : t(`shell.role_${p}`)}</option>)}
        </select>
      </label>
      {persona === "engineer" && lines && lines.length > 0 && (
        <label className="block">
          <span className="mb-1 block px-1 text-xs font-medium text-sidebar-ink/70">{t("shell.opens_on")}</span>
          <select aria-label={t("shell.opens_on")} value={homeLineId ?? ""} className={SELECT}
            onChange={async (e) => {
              const id = e.target.value || null;
              await setHomeLine(id);
              onNavigate?.();
              if (id) router.push(landingPath("engineer", id));
            }}>
            <option value="">{t("shell.no_home_line")}</option>
            {lines.map((l) => <option key={l.id} value={l.id}>{l.name} · {l.plant}</option>)}
          </select>
        </label>
      )}
    </div>
  );
}
