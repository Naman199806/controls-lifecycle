/** Colour-blind check for the chart palette: simulate three kinds of colour blindness (Machado 2009, full severity)
 *  and measure how far apart two colours still are (CIE76 distance in Lab). Pure maths, no DOM. */
export type Rgb = [number, number, number];

const MATRIX = {
  protanopia: [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
  deuteranopia: [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
  tritanopia: [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]],
} as const;
export type Vision = "normal" | keyof typeof MATRIX;
export const VISIONS: Vision[] = ["normal", "protanopia", "deuteranopia", "tritanopia"];

export function hexToRgb(hex: string): Rgb {
  const h = hex.replace("#", "");
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255) as Rgb;
}
const lin = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const clamp = (n: number) => Math.min(1, Math.max(0, n));

export function simulate(rgb: Rgb, vision: Vision): Rgb {
  const l = rgb.map(lin) as Rgb;
  if (vision === "normal") return l;
  const m = MATRIX[vision];
  return m.map((row) => clamp(row[0] * l[0] + row[1] * l[1] + row[2] * l[2])) as Rgb;
}

function lab([r, g, b]: Rgb): Rgb {
  const x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047;
  const y = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  const z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883;
  const f = (t: number) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
  return [116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))];
}

/** How different two hex colours look to a person with the given vision (0 = identical, ~100 = black vs white). */
export function distance(a: string, b: string, vision: Vision = "normal"): number {
  const p = lab(simulate(hexToRgb(a), vision));
  const q = lab(simulate(hexToRgb(b), vision));
  return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
}

/** The closest pair in a palette under every kind of vision. */
export function worstPair(colors: string[]): { distance: number; a: number; b: number; vision: Vision } {
  let worst = { distance: Infinity, a: -1, b: -1, vision: "normal" as Vision };
  for (const vision of VISIONS) {
    for (let i = 0; i < colors.length; i++) {
      for (let j = i + 1; j < colors.length; j++) {
        const d = distance(colors[i], colors[j], vision);
        if (d < worst.distance) worst = { distance: d, a: i, b: j, vision };
      }
    }
  }
  return worst;
}
