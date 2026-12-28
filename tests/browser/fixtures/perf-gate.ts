/**
 * Brief 320 (the same rule as tests/perf/gate.py): a timing is the median of several runs. Over its limit by 20% or less
 * it is measured once more, both numbers are printed and the second decides. Further over, it fails at once.
 *
 * Brief 348: a GitHub runner can be much slower than the next one. Before judging, a fixed piece of work is timed on the
 * runner and the limit is multiplied by how much slower it was than REFERENCE_MS: never less than 1, at most 1.6.
 */
import type { Browser } from "@playwright/test";

const RUNS = 3;
/** The fixed work below, on a 4x throttled CPU, on the faster GitHub runners (see the "runner speed" line in the log). */
export const REFERENCE_MS = 180;
export const MAX_SCALE = 1.6;

export const speedScale = (workMs: number) => Math.min(MAX_SCALE, Math.max(1, workMs / REFERENCE_MS));

/** A frame-time budget on this runner. A 60 Hz screen only shows whole frames (33 ms or 50, nothing between), so the
 *  scaled budget is rounded to the nearest frame; the 1 ms covers the screen's own rounding. */
const SCREEN_FRAME_MS = 1000 / 60;
export const frameLimit = (budgetMs: number, scale: number) => Math.round((budgetMs * scale) / SCREEN_FRAME_MS) * SCREEN_FRAME_MS + 1;

/** In the page: what a busy screen costs (compiling script, building rows, style and layout, JSON). Returns ms. */
function fixedWork() {
  const start = performance.now();
  const host = document.body.appendChild(document.createElement("div"));
  for (let round = 0; round < 12; round++) {
    const rows = Array.from({ length: 400 }, (_, i) => ({ id: i, name: `sample ${round}-${i}`, qty: (i * 37) % 101 }));
    const parsed = (JSON.parse(JSON.stringify(rows)) as typeof rows).sort((a, b) => a.qty - b.qty);
    const source = Array.from({ length: 150 }, (_, i) => `function f${round}_${i}(x){return x*${i}+${round}}`).join("");
    new Function(`${source};return f${round}_1(2)`)();
    host.textContent = "";
    for (const r of parsed) {
      const row = host.appendChild(document.createElement("div"));
      row.style.display = "flex";
      row.textContent = `${r.name} ${r.qty}`;
    }
    void host.offsetHeight;
  }
  host.remove();
  return performance.now() - start;
}

const measured = new Map<number, Promise<{ workMs: number; scale: number }>>();

/** This runner's speed, timed once per worker and printed in the log. The fastest of 7 runs: anything else going on
 *  only makes a run slower, and would make the budgets too lenient. Call it before the test opens a page. */
export function runnerSpeed(browser: Browser, rate = 4) {
  let speed = measured.get(rate);
  if (!speed) {
    speed = (async () => {
      const context = await browser.newContext();
      const page = await context.newPage();
      await (await context.newCDPSession(page)).send("Emulation.setCPUThrottlingRate", { rate });
      const times: number[] = [];
      for (let i = 0; i < 7; i++) times.push(await page.evaluate(fixedWork));
      await context.close();
      const workMs = Math.min(...times);
      const scale = speedScale(workMs);
      console.log(`PERF runner speed (${rate}x CPU): fixed work ${Math.round(workMs)} ms (median ${Math.round(median(times))} ms, reference ${REFERENCE_MS} ms), budgets x${scale.toFixed(2)}`);
      return { workMs, scale };
    })();
    measured.set(rate, speed);
  }
  return speed;
}

/** 20 full pictures on a runner that holds 30 fps. Eight runs in Dec 2026: 78 to 124 ms gave a 33 ms frame on the 60-machine
 *  line, 129 and 175 ms gave 50 ms, for the same code. The scripts' speed did not tell the two apart. */
export const DRAW_REFERENCE_MS = 100;
export const drawScale = (drawMs: number | null) => (drawMs === null ? 1 : Math.min(MAX_SCALE, Math.max(1, drawMs / DRAW_REFERENCE_MS)));

/** How much slower this runner draws than the reference: scales a 3D budget as `runnerSpeed` scales the others. */
export async function drawingSpeed(browser: Browser) {
  const context = await browser.newContext({ viewport: { width: 1180, height: 820 } });
  const page = await context.newPage();
  const ms = await page.evaluate(() => {
    const canvas = Object.assign(document.createElement("canvas"), { width: 1180, height: 820 });
    const gl = canvas.getContext("webgl");
    if (!gl) return null;
    const program = gl.createProgram()!;
    for (const [type, code] of [
      [gl.VERTEX_SHADER, "attribute vec2 p; void main() { gl_Position = vec4(p, 0.0, 1.0); }"],
      [gl.FRAGMENT_SHADER, "precision mediump float; void main() { gl_FragColor = vec4(fract(gl_FragCoord.xy * 0.01), 0.5, 0.1); }"],
    ] as const) {
      const shader = gl.createShader(type)!;
      gl.shaderSource(shader, code);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const at = gl.getAttribLocation(program, "p");
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, 2, gl.FLOAT, false, 0, 0);
    gl.enable(gl.BLEND);
    const times = Array.from({ length: 7 }, () => {
      const start = performance.now();
      for (let i = 0; i < 20; i++) gl.drawArrays(gl.TRIANGLES, 0, 3);
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));       // waits until it is drawn
      return performance.now() - start;
    });
    return Math.min(...times);
  });
  await context.close();
  console.log(`PERF drawing speed: ${ms === null ? "no WebGL" : `${ms.toFixed(1)} ms for 20 full pictures`} (reference ${DRAW_REFERENCE_MS} ms), 3D budgets x${drawScale(ms).toFixed(2)}`);
  return drawScale(ms);
}

export const median = (xs: number[]) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];

export async function medianOf(measure: () => Promise<number>, runs = RUNS) {
  const values: number[] = [];
  for (let i = 0; i < runs; i++) values.push(await measure());
  return median(values);
}

export const nearMiss = (value: number, limit: number) => value >= limit && value <= limit * 1.2;

/** The number to judge against `limit`: `first`, or a second measurement when `first` just misses it. */
export async function settle(label: string, first: number, limit: number, again: () => Promise<number>) {
  if (!nearMiss(first, limit)) return first;
  const retry = await again();
  console.log(`PERF ${label}: first ${Math.round(first)} ms, retry ${Math.round(retry)} ms (limit ${Math.round(limit)} ms)`);
  return retry;
}
