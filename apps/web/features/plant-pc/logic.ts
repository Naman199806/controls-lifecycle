/** The words for one plant PC problem (brief 367). The server's fixed rules decide; this only says it in the page's
 *  language, with the same sentences and steps as the notice. */
import type { Translate } from "@/lib/i18n/locale";
import type { Problem } from "./types";

export function message(p: Pick<Problem, "code" | "values">, t: Translate): string {
  const v = p.values as Record<string, unknown>;
  const free = Number(v.free_gb ?? 0).toFixed(1);
  const count = Number(v.count ?? 0);
  if (p.code === "disk_filling") {
    const days = Number(v.days ?? 0);
    if (days < 1) return t("plant_pc.msg.disk_filling_under", { free });
    const whole = Math.round(days);
    return whole === 1 ? t("plant_pc.msg.disk_filling_one", { free }) : t("plant_pc.msg.disk_filling", { free, days: whole });
  }
  if (p.code === "restarts") {
    const parts = [v.near ? t("plant_pc.msg.restarts_near", { count, near: String(v.near) }) : t("plant_pc.msg.restarts", { count })];
    for (const cause of ["power", "crash"] as const) {
      const n = Number(v[cause] ?? 0);
      if (n) parts.push(n === 1 ? t(`plant_pc.msg.${cause}_one`) : t(`plant_pc.msg.${cause}`, { n }));
    }
    return parts.join(" ");
  }
  const said = t(`plant_pc.msg.${p.code}`, { free, count });
  return v.restart_pending ? `${said} ${t("plant_pc.msg.restart_waiting")}` : said;
}

/** The name Windows shows in Services; never translated. */
const SERVICE = "Controls Lifecycle Collector";

/** Three steps a plant's IT can follow. */
export function steps(code: string, t: Translate): string[] {
  const first = code.startsWith("disk") ? "disk" : code;
  const rest = code.startsWith("service") ? "service" : first;
  return [t(`plant_pc.step.${first}.1`), t(`plant_pc.step.${rest}.2`, { name: SERVICE }), t(`plant_pc.step.${rest}.3`)];
}
