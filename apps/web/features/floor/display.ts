/** Readable-in-the-plant settings (brief 205): high contrast and text size, kept on the device. */
export const DISPLAY_KEY = "racklore.floor.display.v1";
export const TEXT_SIZES = ["normal", "large", "xlarge"] as const;
export type TextSize = (typeof TEXT_SIZES)[number];
export interface Display { contrast: boolean; size: TextSize }
export const DEFAULT_DISPLAY: Display = { contrast: false, size: "normal" };

export function parseDisplay(raw: string | null | undefined): Display {
  try {
    const v = JSON.parse(raw ?? "");
    return { contrast: v?.contrast === true, size: TEXT_SIZES.includes(v?.size) ? v.size : "normal" };
  } catch { return DEFAULT_DISPLAY; }
}
export const nextSize = (s: TextSize): TextSize => TEXT_SIZES[(TEXT_SIZES.indexOf(s) + 1) % TEXT_SIZES.length];
export const SIZE_PCT: Record<TextSize, number> = { normal: 100, large: 120, xlarge: 140 };
