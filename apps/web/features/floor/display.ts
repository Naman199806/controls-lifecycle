/** Readable-in-the-plant settings (brief 205): high contrast and text size, kept on the device. */
export const DISPLAY_KEY = "racklore.floor.display.v1";
export const TEXT_SIZES = ["normal", "large", "xlarge"] as const;
export type TextSize = (typeof TEXT_SIZES)[number];
/** `contrast` is the sunlight theme; `auto` lets the device light sensor switch it; `glove` is glove mode (on by default on the floor). */
export interface Display { contrast: boolean; size: TextSize; glove: boolean; auto: boolean }
export const DEFAULT_DISPLAY: Display = { contrast: false, size: "normal", glove: true, auto: false };
/** Bright daylight on a screen, in lux: above this the sunlight theme is worth switching on by itself. */
export const SUNLIGHT_LUX = 10000;
export const wantsSunlight = (lux: number | null | undefined): boolean => typeof lux === "number" && lux >= SUNLIGHT_LUX;

export function parseDisplay(raw: string | null | undefined): Display {
  try {
    const v = JSON.parse(raw ?? "");
    return { contrast: v?.contrast === true, size: TEXT_SIZES.includes(v?.size) ? v.size : "normal", glove: v?.glove !== false, auto: v?.auto === true };
  } catch { return DEFAULT_DISPLAY; }
}
export const nextSize = (s: TextSize): TextSize => TEXT_SIZES[(TEXT_SIZES.indexOf(s) + 1) % TEXT_SIZES.length];
export const SIZE_PCT: Record<TextSize, number> = { normal: 100, large: 120, xlarge: 140 };
