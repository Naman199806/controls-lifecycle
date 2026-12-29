"use client";
import { ErrorNotice } from "@/components/ui/error-notice";
import { cx } from "@/components/ui/primitives";
import { useApiKeysT } from "@/lib/i18n/apikeys";
import type { LineChoice } from "./api";

/** Tick the lines a collector's key serves. */
export function LinePicker({ lines, error, value, onChange }: {
  lines: LineChoice[] | null; error: unknown; value: string[]; onChange: (ids: string[]) => void;
}) {
  const { t } = useApiKeysT();
  return (
    <fieldset>
      <legend className="mb-1 text-xs font-medium text-ink">{t("apikeys.lines")}</legend>
      <p className="mb-2 text-xs text-ink-muted">{t("apikeys.lines_hint")}</p>
      {error != null ? <ErrorNotice error={error} />
        : !lines ? <p role="status" className="text-sm text-ink-muted">{t("apikeys.loading_lines")}</p>
        : lines.length === 0 ? <p className="text-sm text-ink-muted">{t("apikeys.no_lines")}</p>
        : (
          <div className="grid max-h-56 gap-1 overflow-y-auto sm:grid-cols-2">
            {lines.map((l) => (
              <label key={l.id} className={cx("flex min-h-10 cursor-pointer items-center gap-2 rounded-md border px-2 text-sm",
                value.includes(l.id) ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:bg-surface-sunken")}>
                <input type="checkbox" className="accent-accent" checked={value.includes(l.id)}
                  onChange={() => onChange(value.includes(l.id) ? value.filter((x) => x !== l.id) : [...value, l.id])} />
                <span className="min-w-0 break-words">{l.name}</span>
              </label>
            ))}
          </div>
        )}
    </fieldset>
  );
}
