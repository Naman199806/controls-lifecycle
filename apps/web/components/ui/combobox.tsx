"use client";
/**
 * The one "type to pick" control (brief 222), on Base UI. Suggestions show before anything is typed; typing filters;
 * arrow keys move, Enter picks, Escape closes. The caller ranks and limits the options, so every list follows its own
 * fixed rule. Picking clears the box: the chosen value is shown by the caller. Rows are 44px high on phones.
 */
import { Combobox as Base } from "@base-ui/react/combobox";
import { useMemo, useState, type ReactNode } from "react";
import { cx } from "./primitives";

export interface Option {
  id: string;
  label: string;
  /** A second line: status, time, stock. */
  detail?: string;
  /** Short text at the right: a count. */
  hint?: string;
  /** A colour class for a small dot; the label is always shown too. */
  dot?: string;
  disabled?: boolean;
}

export function Combobox({ label, placeholder, options, onPick, empty = "Nothing matches.", disabled, onOpen }: {
  /** Accessible name of the box and its list. */
  label: string;
  placeholder?: string;
  options: (query: string) => Option[];
  onPick: (o: Option) => void;
  empty?: ReactNode;
  disabled?: boolean;
  /** Called when the list opens, to load what it needs. */
  onOpen?: () => void;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const items = useMemo(() => options(query), [options, query]);
  return (
    <Base.Root<Option> items={items} filter={null} value={null} autoHighlight disabled={disabled} inputValue={query} open={open}
      onInputValueChange={(v, d) => setQuery(d.reason === "item-press" ? "" : v)}
      onOpenChange={(v) => { setOpen(v); if (v) onOpen?.(); else setQuery(""); }}
      onValueChange={(o) => { if (o) { onPick(o); setQuery(""); } }}
      itemToStringLabel={(o) => o.label}>
      <Base.Input aria-label={label} placeholder={placeholder} autoComplete="off"
        className="min-h-11 w-full rounded-md border border-line-strong bg-surface px-3 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-60 md:min-h-9" />
      <Base.Portal>
        <Base.Positioner side="bottom" align="start" sideOffset={4} collisionPadding={8} className="z-50 outline-none">
          <Base.Popup className="max-h-[min(60vh,var(--available-height))] w-[var(--anchor-width)] min-w-60 max-w-[calc(100vw-1rem)] overflow-y-auto rounded-lg border border-line bg-surface p-1 shadow-pop outline-none">
            <Base.Empty>{items.length === 0 && <p className="px-3 py-2 text-sm text-ink-muted">{empty}</p>}</Base.Empty>
            <Base.List aria-label={label}>
              {(o: Option) => (
                <Base.Item key={o.id} value={o} disabled={o.disabled}
                  className={cx("flex min-h-11 cursor-default items-center gap-2 rounded-md px-3 py-1.5 text-sm text-ink outline-none data-[highlighted]:bg-accent-soft data-[disabled]:text-ink-faint md:min-h-9")}>
                  {o.dot && <span aria-hidden className={cx("size-2 shrink-0 rounded-full", o.dot)} />}
                  <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{o.label}{o.detail && <span className="block text-xs text-ink-muted">{o.detail}</span>}</span>
                  {o.hint && <span className="shrink-0 text-xs text-ink-muted">{o.hint}</span>}
                </Base.Item>
              )}
            </Base.List>
          </Base.Popup>
        </Base.Positioner>
      </Base.Portal>
    </Base.Root>
  );
}
