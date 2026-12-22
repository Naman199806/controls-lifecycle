/** "A person just changed their language, glove mode or glare mode" (brief 319). The switches say it here and the
 *  account sync (features/floor-mode/account-sync) listens, so the switches need to know nothing about accounts. */
export interface SettingsChoice { locale?: "en" | "es"; glove?: boolean; glare?: boolean }

const listeners = new Set<(c: SettingsChoice) => void>();
export function emitChoice(c: SettingsChoice): void { listeners.forEach((l) => l(c)); }
export function onChoice(l: (c: SettingsChoice) => void): () => void {
  listeners.add(l);
  return () => { listeners.delete(l); };
}
