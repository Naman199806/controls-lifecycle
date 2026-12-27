/** Pure: fit the camera to the machines and their labels (brief 342, Dec 26 notes). The frame is as tall as the line
 *  needs, and a long line runs down a narrow screen instead of lying across it as a thin strip. */
import { FOV_DEG, type Block, type Pose, type Vec3 } from "./scene";

/** Room left round the machines for their labels, in px of the picture. */
export const LABEL_PAD = (width: number) => ({ top: width < 600 ? 96 : 140, side: Math.min(90, Math.round(width * 0.2)), bottom: 20 });
/** A frame shorter than this has no room to stack labels above the machines. */
const MIN_HEIGHT = 360;
/** The orbit view's look down (the same angle as `cameraFor`), and straight down but for a hair. */
export const PITCH = { orbit: (Math.atan2(0.65, 0.76) * 180) / Math.PI, top: 89.9 };
/** The line is turned only when that makes it clearly bigger on screen. */
const TURN_GAIN = 0.85;

export function fitPoints(all: ReadonlyArray<Block>): Vec3[] {
  const made = all.filter((b) => b.kind === "machine" || b.kind === "conveyor");
  const points = (made.length ? made : all).flatMap((b) => b.ring.flatMap(([x, z]): Vec3[] => [[x, 0, z], [x, b.height, z]]));
  return points.length ? points : [[0, 0, 0]];
}

type Size = { width: number; height: number };
const add = (a: Vec3, b: Vec3, k = 1): Vec3 => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

/** The nearest camera, at this angle, that has every point inside the room left beside the labels, centred in it. */
export function fitPose(points: ReadonlyArray<Vec3>, size: Size, { yawDeg, pitchDeg }: { yawDeg: number; pitchDeg: number }): Pose {
  const yaw = (yawDeg * Math.PI) / 180, pitch = (pitchDeg * Math.PI) / 180;
  const away: Vec3 = [Math.sin(yaw) * Math.cos(pitch), Math.sin(pitch), Math.cos(yaw) * Math.cos(pitch)];
  const right: Vec3 = [Math.cos(yaw), 0, -Math.sin(yaw)];
  const up: Vec3 = [-Math.sin(yaw) * Math.sin(pitch), Math.cos(pitch), -Math.cos(yaw) * Math.sin(pitch)];
  const pad = LABEL_PAD(size.width);
  const perUnit = size.height / 2 / Math.tan((FOV_DEG * Math.PI) / 360);
  const half = Math.max(20, size.width / 2 - pad.side);
  const above = Math.max(20, size.height / 2 - pad.top), below = Math.max(20, size.height / 2 - pad.bottom);
  const span = (i: number) => (Math.min(...points.map((p) => p[i])) + Math.max(...points.map((p) => p[i]))) / 2;
  let target: Vec3 = [span(0), span(1), span(2)];
  let distance = 6;
  for (let pass = 0; pass < 8; pass++) {
    const seen = points.map((p) => {
      const to = add(p, target, -1);
      return { x: dot(to, right), y: dot(to, up), near: dot(to, away) };
    });
    distance = Math.max(6, ...seen.map((s) => s.near + (Math.abs(s.x) * perUnit) / half),
      ...seen.map((s) => s.near + (Math.abs(s.y) * perUnit) / (s.y > 0 ? above : below)));
    // Where the points fall on screen now, and the move that puts their middle in the middle of the room.
    const at = seen.map((s) => ({ x: (s.x * perUnit) / Math.max(0.1, distance - s.near), y: (s.y * perUnit) / Math.max(0.1, distance - s.near) }));
    const mid = (v: number[]) => (Math.min(...v) + Math.max(...v)) / 2;
    const offX = mid(at.map((a) => a.x)), offY = mid(at.map((a) => a.y)) - (pad.bottom - pad.top) / 2;
    if (pass < 7) target = add(add(target, right, (offX * distance) / perUnit), up, (offY * distance) / perUnit);
  }
  return { position: add(target, away, distance), target };
}

const away = ({ position, target }: Pose) => Math.hypot(...add(position, target, -1));

/** The camera and the frame's height for a line drawn `width` px wide and at most `maxHeight` tall. */
export function fitLine(all: ReadonlyArray<Block>, width: number, maxHeight: number, view: "orbit" | "top"): { pose: Pose; height: number; yawDeg: number } {
  const points = fitPoints(all), pitchDeg = PITCH[view];
  const tallest = Math.max(MIN_HEIGHT, Math.round(maxHeight));
  const flat = fitPose(points, { width, height: tallest }, { yawDeg: 0, pitchDeg });
  const turned = fitPose(points, { width, height: tallest }, { yawDeg: 90, pitchDeg });
  // Only a narrow, upright frame turns the line: a wide screen keeps the drawing the way the 2D map shows it.
  const yawDeg = width < tallest && away(turned) < away(flat) * TURN_GAIN ? 90 : 0;
  const best = yawDeg ? turned : flat;
  const pad = LABEL_PAD(width);
  const ys = points.map((p) => screenY(best, { width, height: tallest }, p));
  const height = Math.min(tallest, Math.max(MIN_HEIGHT, Math.ceil(Math.max(...ys) - Math.min(...ys) + pad.top + pad.bottom)));
  return { pose: height === tallest ? best : fitPose(points, { width, height }, { yawDeg, pitchDeg }), height, yawDeg };
}

function screenY({ position, target }: Pose, size: Size, p: Vec3): number {
  const back = add(position, target, -1), length = Math.hypot(...back) || 1;
  const flat = Math.hypot(back[0], back[2]) || 1;
  const n: Vec3 = [back[0] / length, back[1] / length, back[2] / length];
  const up: Vec3 = [(-n[0] * n[1] * length) / flat, (flat / length), (-n[2] * n[1] * length) / flat];
  const to = add(p, position, -1);
  return size.height / 2 - (dot(to, up) * size.height) / 2 / Math.tan((FOV_DEG * Math.PI) / 360) / Math.max(0.1, -dot(to, n));
}

/** Where a machine's label hangs: over its middle, above the highest point of it on screen. */
export function topOfBlock(block: Pick<Block, "ring" | "height" | "centre">, project: (p: Vec3) => { x: number; y: number }, extra = 0): { x: number; y: number } {
  const y = Math.min(...block.ring.map(([x, z]) => project([x, block.height + extra, z]).y));
  return { x: project([block.centre[0], block.height, block.centre[1]]).x, y };
}

/** The tallest the picture is on a page: 70% of the window, at most 704 px (browser only). */
export const frameMax = () => (typeof window === "undefined" ? 640 : Math.min(704, Math.round(window.innerHeight * 0.7)));
