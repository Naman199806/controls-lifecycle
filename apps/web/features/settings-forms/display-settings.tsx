"use client";
/** Me > Settings: how this browser shows tables and lists. A form like the others: pick, Save, "Saved" in words, and a
 *  guard if you leave with an unsaved pick. Density is kept in this browser only (brief 248). */
import { useState } from "react";
import { Form, SaveBar, SavedNotice, UnsavedGuard } from "@/components/form";
import { setDensity, useDensity, type Density } from "@/components/ui/density";
import { Card, CardHeader } from "@/components/ui/primitives";

const OPTIONS: Array<{ value: Density; label: string; hint: string }> = [
  { value: "comfortable", label: "Comfortable", hint: "More room in tables and lists" },
  { value: "compact", label: "Compact", hint: "More rows on a laptop screen. Phones keep large targets" },
];

export function DisplaySettings() {
  const current = useDensity();
  const [picked, setPicked] = useState<Density | null>(null);
  const [saved, setSaved] = useState(false);
  const value = picked ?? current;
  const dirty = value !== current;
  return (
    <Card aria-label="Display settings" data-testid="display-settings">
      <CardHeader title="Display" subtitle="Kept in this browser. Other people and other devices keep their own." />
      <Form label="Display settings" className="space-y-3 p-4" onSubmit={(e) => { e.preventDefault(); setDensity(value); setPicked(null); setSaved(true); }}>
        <UnsavedGuard dirty={dirty} />
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold text-ink">Density</legend>
          <div className="flex flex-wrap gap-2">
            {OPTIONS.map((o) => (
              <label key={o.value} className="flex min-h-11 cursor-pointer items-start gap-2 rounded-md border border-line-strong bg-surface px-3 py-2 text-sm has-[:checked]:border-focus has-[:checked]:bg-accent-soft">
                <input type="radio" name="density" value={o.value} checked={value === o.value} onChange={() => { setPicked(o.value); setSaved(false); }} className="mt-1" />
                <span><span className="block font-medium text-ink">{o.label}</span><span className="block text-xs text-ink-muted">{o.hint}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        <SavedNotice show={saved && !dirty} what="Display settings" />
        <SaveBar dirty={dirty} label="Save display settings" onCancel={dirty ? () => setPicked(null) : undefined} />
      </Form>
    </Card>
  );
}
