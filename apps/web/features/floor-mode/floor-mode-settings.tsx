"use client";
/** Me > Settings: the language, glove mode and glare mode of this device (brief 304). The floor app has the same
 *  switches on its own screens; all of them write the same saved values. */
import { Card, CardHeader } from "@/components/ui/primitives";
import { LOCALES } from "@/lib/i18n";
import { useLocale, useT } from "@/lib/i18n/use-locale";
import { useDeviceMode } from "./device";

const CHOICE = "flex min-h-14 cursor-pointer items-center gap-3 rounded-md border border-line-strong bg-surface px-3 py-2 text-base text-ink has-[:checked]:border-focus has-[:checked]:bg-accent-soft";

export function FloorModeSettings() {
  const { t } = useT();
  const { locale, set } = useLocale();
  const mode = useDeviceMode();
  return (
    <Card aria-label={t("mode.title")} data-testid="floor-mode-settings">
      <CardHeader title={t("mode.title")} subtitle={t("mode.sub")} />
      <div className="space-y-4 p-4">
        <fieldset>
          <legend className="text-sm font-semibold text-ink">{t("mode.language")}</legend>
          <div className="mt-2 flex flex-wrap gap-3">
            {LOCALES.map((l) => (
              <label key={l} lang={l} className={CHOICE}>
                <input type="radio" name="floor-language" value={l} checked={locale === l} onChange={() => set(l)} />
                {t(`mode.lang_${l}`)}
              </label>
            ))}
          </div>
        </fieldset>
        <label className={CHOICE}>
          <input type="checkbox" checked={mode.glove} onChange={(e) => mode.set({ glove: e.target.checked })} />
          <span><span className="block font-medium">{t("mode.glove")}</span><span className="block text-sm text-ink-muted">{t("mode.glove_hint")}</span></span>
        </label>
        <label className={CHOICE}>
          <input type="checkbox" checked={mode.contrast} onChange={(e) => mode.set({ contrast: e.target.checked })} />
          <span><span className="block font-medium">{t("mode.glare")}</span><span className="block text-sm text-ink-muted">{t("mode.glare_hint")}</span></span>
        </label>
      </div>
    </Card>
  );
}
