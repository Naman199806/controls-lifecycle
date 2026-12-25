/** The concrete floor of the 3D view (brief 339): painted once onto a canvas with the soft shadows and the contact of
 *  everything standing on it, so a frame costs one texture and no shadow pass. Repainted only when the scene is rebuilt
 *  (a new layout or look). The speckle is seeded: the same floor every time. */
import { cornersOf, shadowOf, type Box, type Look, type Point } from "./surroundings";

const MAX_PX = 2048;
const JOINT_M = 5;

const css = (hex: number) => `#${hex.toString(16).padStart(6, "0")}`;

/** `area` is the floor's rectangle in metres: its near-left corner and its size. `zones` are the drawn areas, marked
 *  on the floor as a faint tint and outline so the shadows show through them. */
export function paintFloor(area: { x: number; z: number; width: number; depth: number }, look: Look, standing: ReadonlyArray<Box>, zones: ReadonlyArray<Point[]>): HTMLCanvasElement {
  const perM = Math.min(48, MAX_PX / Math.max(area.width, area.depth));
  const make = () => {
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(area.width * perM));
    canvas.height = Math.max(1, Math.round(area.depth * perM));
    return [canvas, canvas.getContext("2d")!] as const;
  };
  const [canvas, paint] = make();
  const { width, height } = canvas;
  paint.fillStyle = css(look.floor);
  paint.fillRect(0, 0, width, height);
  let seed = 339;
  const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
  paint.fillStyle = css(look.speck);
  paint.globalAlpha = 0.5;
  for (let i = Math.round((width * height) / 90); i > 0; i--) paint.fillRect(random() * width, random() * height, 1 + random() * 1.5, 1 + random() * 1.5);
  paint.globalAlpha = 1;
  paint.fillStyle = css(look.joint);
  for (let x = JOINT_M; x < area.width; x += JOINT_M) paint.fillRect(x * perM, 0, Math.max(1, perM * 0.04), height);
  for (let z = JOINT_M; z < area.depth; z += JOINT_M) paint.fillRect(0, z * perM, width, Math.max(1, perM * 0.04));

  const trace = (on: CanvasRenderingContext2D, ring: Point[]) => {
    on.beginPath();
    ring.forEach(([x, z], i) => on[i ? "lineTo" : "moveTo"]((x - area.x) * perM, (z - area.z) * perM));
    on.closePath();
  };
  paint.fillStyle = paint.strokeStyle = css(look.line);
  paint.lineWidth = Math.max(1, perM * 0.08);
  for (const ring of zones) {
    trace(paint, ring);
    paint.globalAlpha = 0.08;
    paint.fill();
    paint.globalAlpha = 0.6;
    paint.stroke();
  }
  paint.globalAlpha = 1;

  /** The union of the outlines, blurred as one, so shadows that overlap are not darker. */
  const soften = (rings: Point[][], blurM: number, alpha: number) => {
    const [layer, on] = make();
    for (const ring of rings) {
      trace(on, ring);
      on.fill();
    }
    // Drawn off the canvas with its blurred shadow thrown back onto it: soft edges in every browser.
    paint.save();
    paint.globalAlpha = alpha;
    paint.shadowColor = "black";
    paint.shadowBlur = blurM * perM;
    paint.shadowOffsetX = width * 2;
    paint.drawImage(layer, -width * 2, 0);
    paint.restore();
  };
  if (look.shadow) {
    soften(standing.map(shadowOf), 0.45, look.shadow);
    soften(standing.filter((b) => b.y < 0.05).map((b) => cornersOf({ ...b, w: b.w + 0.08, d: b.d + 0.08 })), 0.2, look.shadow);
  }
  return canvas;
}
