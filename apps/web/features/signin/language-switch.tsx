"use client";
/** Brief 385: the language of the first pages is the browser's until a person says otherwise, here. */
import { cx } from "@/components/ui/primitives";
import { rememberSignInChoice } from "@/features/floor-mode/account";
import { setLocale } from "@/lib/i18n/current-locale";
import { LOCALES, type Locale } from "@/lib/i18n/locale";
import { useSigninT } from "@/lib/i18n/signin";

/** Each language by its own name, whatever the page is in. */
const NAME: Record<Locale, string> = { en: "English", es: "Español" };

export function LanguageSwitch({ className }: { className?: string }) {
  const { t, locale } = useSigninT();
  function pick(l: Locale) {
    try { rememberSignInChoice(window.localStorage, l); } catch { /* blocked storage: the choice lasts until reload */ }
    setLocale(l);
  }
  return (
    <div role="group" aria-label={t("signin.lang_label")} data-language-switch className={cx("flex justify-end gap-1", className)}>
      {LOCALES.map((l) => (
        <button key={l} type="button" lang={l} aria-pressed={l === locale} onClick={() => pick(l)}
          className={cx("min-h-11 rounded-md border px-3 text-sm focus-visible:outline-2 focus-visible:outline-accent md:min-h-9",
            l === locale ? "border-line-strong bg-surface font-semibold text-ink" : "border-transparent text-ink-muted hover:text-ink")}>
          {NAME[l]}
        </button>
      ))}
    </div>
  );
}
