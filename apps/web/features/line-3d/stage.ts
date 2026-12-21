/** The three.js side of the 3D line view (brief 312): the published footprints raised to their height, coloured by the
 *  same states as the 2D map. three is imported when this is first called, so it stays out of every other page. It draws
 *  only when something changed (a shop-floor tablet should not warm up for a still picture). Read-only. */
import { along, bufferFill, linkPath, type Point } from "../line-map/geometry";
import { MAP_STATES, type MapState } from "../line-map/state";
import type { LiveMachine } from "../live/types";
import type { Layout } from "../line-map/types";
import { blocks, cameraFor, EYE_M, fitModel, floorOf, FOV_DEG, walkStep, type Block, type Pose, type ViewName } from "./scene";

/** Where a machine is on the screen, in px inside the view: above it (its label) and its middle (hover and tap). */
export interface Spot { x: number; y: number; bodyX: number; bodyY: number; inView: boolean }

export interface Stage {
  update(machines: ReadonlyArray<LiveMachine>, states: ReadonlyMap<string, MapState>, constraintId: string | null): void;
  setView(view: ViewName): void;
  /** Arrow keys, + and -, 0. False when the key is not one of them. */
  key(key: string): boolean;
  /** The machine under a screen point, or null. */
  pick(clientX: number, clientY: number): string | null;
  /** Bring a machine into view (keyboard focus on one that is off screen or behind the camera). */
  reveal(machineId: string): void;
  dispose(): void;
}

export async function createStage(host: HTMLElement, { layout, models, light, onFrame, onLost }: {
  layout: Layout;
  /** A weak device: no smoothing of edges, and fewer pixels from the start. */
  light: boolean;
  models: ReadonlyMap<string, ArrayBuffer>;
  onFrame: (spots: ReadonlyMap<string, Spot>, camera: Pose) => void;
  onLost: () => void;
}): Promise<Stage> {
  const THREE = await import("three");
  const { OrbitControls } = await import("three/addons/controls/OrbitControls.js");

  const renderer = new THREE.WebGLRenderer({ antialias: !light, alpha: true, powerPreference: "low-power" });
  let ratio = light ? 0.75 : Math.min(window.devicePixelRatio || 1, 1.5);
  renderer.setPixelRatio(ratio);
  const canvas = renderer.domElement;
  canvas.setAttribute("aria-hidden", "true");
  canvas.style.cssText = "width:100%;height:100%;display:block";
  host.appendChild(canvas);
  canvas.addEventListener("webglcontextlost", onLost);

  // Colours come from the design tokens of the classes the 2D map uses (any CSS colour syntax, read back as RGB).
  const paint = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
  const colour = (className: string, property: "borderTopColor" | "backgroundColor" = "borderTopColor") => {
    const probe = document.createElement("div");
    probe.className = className;
    host.appendChild(probe);
    paint.clearRect(0, 0, 1, 1);
    paint.fillStyle = getComputedStyle(probe)[property];
    paint.fillRect(0, 0, 1, 1);
    probe.remove();
    const [r, g, b] = paint.getImageData(0, 0, 1, 1).data;
    return new THREE.Color().setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace);
  };
  const tones = Object.fromEntries(Object.entries(MAP_STATES).map(([state, s]) => [state, colour(s.box)])) as Record<MapState, import("three").Color>;
  const solid = (className: string) => new THREE.MeshLambertMaterial({ color: colour(className, "backgroundColor") });
  const surfaces = {
    floor: solid("bg-surface"), wall: solid("bg-line-strong"), conveyor: solid("bg-line-strong"),
    zone: solid("bg-accent-soft"), accent: solid("bg-accent"), ink: solid("bg-ink"),
  };
  const edges = new THREE.LineBasicMaterial({ color: colour("bg-ink-muted", "backgroundColor") });

  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f98, 2.4));
  const sun = new THREE.DirectionalLight(0xffffff, 1.2);
  sun.position.set(0.4, 1, 0.7);
  scene.add(sun);

  const floor = floorOf(layout);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(floor.width, floor.depth), surfaces.floor);
  ground.rotation.x = -Math.PI / 2;
  ground.position.set(floor.centre[0], -0.01, floor.centre[1]);
  const span = Math.ceil(Math.max(floor.width, floor.depth));
  const grid = new THREE.GridHelper(span, span, colour("bg-line-strong", "backgroundColor"), colour("bg-line", "backgroundColor"));
  grid.position.set(span / 2, -0.005, span / 2);
  scene.add(ground, grid);

  const raise = (block: Block, material: import("three").Material) => {
    const shape = new THREE.Shape(block.ring.map(([x, z]) => new THREE.Vector2(x, z)));
    const geometry = new THREE.ExtrudeGeometry(shape, { depth: block.height, bevelEnabled: false });
    geometry.rotateX(Math.PI / 2).translate(0, block.height, 0);
    const mesh = new THREE.Mesh(geometry, material);
    mesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(geometry, 30), edges));
    return mesh;
  };

  const all = blocks(layout);
  const machines = all.flatMap((block) => {
    if (!block.machineId) {
      if (block.kind !== "machine") scene.add(raise(block, surfaces[block.kind as "wall" | "conveyor" | "zone"]));
      return [];
    }
    const material = new THREE.MeshLambertMaterial({ color: tones.nodata });
    const box = raise(block, material);
    box.userData.machineId = block.machineId;
    // A pad in the state's colour under the machine: it still shows the state when a model replaces the box.
    const pad = new THREE.Mesh(new THREE.BoxGeometry(block.size[0] + 0.3, 0.03, block.size[1] + 0.3), material);
    pad.position.set(block.centre[0], 0.015, block.centre[1]);
    const halo = new THREE.Mesh(new THREE.BoxGeometry(block.size[0] + 0.9, 0.02, block.size[1] + 0.9), surfaces.accent);
    halo.position.set(block.centre[0], 0.01, block.centre[1]);
    halo.visible = false;
    scene.add(box, pad, halo);
    return [{ block, material, box, halo }];
  });

  if (models.size) {
    const { GLTFLoader } = await import("three/addons/loaders/GLTFLoader.js");
    await Promise.all(machines.map(async ({ block, box }) => {
      const data = models.get(block.machineId!);
      if (!data) return;
      try {
        const { scene: model } = await new GLTFLoader().parseAsync(data.slice(0), "");
        model.rotation.y = (-block.rotationDeg * Math.PI) / 180;
        const bounds = new THREE.Box3().setFromObject(model);
        const fit = fitModel({ min: bounds.min.toArray(), max: bounds.max.toArray() }, block);
        const holder = new THREE.Group();
        holder.add(model);
        holder.scale.setScalar(fit.scale);
        holder.position.set(...fit.position);
        scene.add(holder);
        box.visible = false; // hidden, still the target for hover and tap
      } catch {
        // An unreadable model keeps the box.
      }
    }));
  }

  // Conveyors: the direction of each link, and the buffer level on it when one is mapped.
  const items = new Map(layout.items.map((i) => [i.id, i]));
  const conveyorTop = Math.max(0.9, ...all.filter((b) => b.kind === "conveyor").map((b) => b.height)) + 0.06;
  const links = layout.links.flatMap((link) => {
    const path = linkPath(link, items);
    if (!path) return [];
    const metres = path.map(([x, y]) => [x / 1000, y / 1000] as Point);
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(metres.map(([x, z]) => new THREE.Vector3(x, conveyorTop, z))), edges);
    const mid = along(metres, 0.5);
    const arrow = new THREE.Mesh(new THREE.ConeGeometry(0.22, 0.5, 4), surfaces.ink);
    arrow.position.set(mid.at[0], conveyorTop + 0.25, mid.at[1]);
    arrow.rotation.set(0, (-mid.deg * Math.PI) / 180, -Math.PI / 2, "YZX");
    const fill = new THREE.Group();
    scene.add(line, arrow, fill);
    return [{ link, metres, fill }];
  });

  const camera = new THREE.PerspectiveCamera(FOV_DEG, 1, 0.1, 5000);
  const controls = new OrbitControls(camera, canvas);
  controls.screenSpacePanning = false;
  let view: ViewName = "orbit";
  let frame = 0;
  let size = { width: 1, height: 1 };

  const pose = (): Pose => ({ position: camera.position.toArray(), target: controls.target.toArray() });
  const project = (x: number, y: number, z: number) => {
    const p = new THREE.Vector3(x, y, z).project(camera);
    return { x: ((p.x + 1) / 2) * size.width, y: ((1 - p.y) / 2) * size.height, inView: p.z < 1 && Math.abs(p.x) <= 1 && Math.abs(p.y) <= 1 };
  };
  // Slow frames in a row (only counted while the view is moving): draw fewer pixels, the labels stay sharp.
  let last = 0, slow = 0;
  const draw = (now: number) => {
    frame = 0;
    const gap = now - last;
    last = now;
    slow = gap > 50 && gap < 1000 ? slow + 1 : 0;
    if (slow >= 3 && ratio > 0.4) {
      slow = 0;
      ratio = Math.max(0.4, ratio * 0.7);
      renderer.setPixelRatio(ratio);
      renderer.setSize(size.width, size.height, false);
    }
    renderer.render(scene, camera);
    onFrame(new Map(machines.map(({ block }) => {
      const [x, z] = block.centre;
      const top = project(x, block.height + 0.25, z), body = project(x, block.height / 2, z);
      return [block.machineId!, { x: top.x, y: top.y, bodyX: body.x, bodyY: body.y, inView: top.inView || body.inView }];
    })), pose());
  };
  const invalidate = () => { if (!frame) frame = requestAnimationFrame(draw); };
  controls.addEventListener("change", invalidate);

  const place = ({ position, target }: Pose) => {
    camera.position.set(...position);
    controls.target.set(...target);
    camera.lookAt(controls.target);
    controls.update();
    invalidate();
  };
  const setView = (next: ViewName) => {
    view = next;
    // Walking looks around from where you stand; orbit, pan and zoom circle a point on the floor.
    controls.enabled = next !== "walk";
    // Never under the floor; walking looks level, which that limit would tip.
    controls.maxPolarAngle = next === "walk" ? Math.PI : Math.PI / 2 - 0.03;
    place(cameraFor(next, floor, size.width / size.height));
  };

  let touched = false;
  controls.addEventListener("start", () => { touched = true; });
  const resize = () => {
    size = { width: host.clientWidth || 1, height: host.clientHeight || 1 };
    renderer.setSize(size.width, size.height, false);
    camera.aspect = size.width / size.height;
    camera.updateProjectionMatrix();
    if (touched) invalidate();
    else setView(view);
  };
  const watch = new ResizeObserver(resize);
  watch.observe(host);
  resize();

  const walk = (key: string) => {
    const next = walkStep(pose(), key);
    if (next) place(next);
    return next != null;
  };
  // Walk view: drag sideways to turn, up and down to step; the wheel steps too.
  let drag: [number, number] | null = null;
  const down = (e: PointerEvent) => { if (view === "walk") { drag = [e.clientX, e.clientY]; canvas.setPointerCapture(e.pointerId); } };
  const move = (e: PointerEvent) => {
    if (!drag) return;
    const dx = e.clientX - drag[0], dy = e.clientY - drag[1];
    if (Math.abs(dx) >= 24) { walk(dx < 0 ? "ArrowRight" : "ArrowLeft"); drag = [e.clientX, drag[1]]; touched = true; }
    if (Math.abs(dy) >= 24) { walk(dy > 0 ? "ArrowUp" : "ArrowDown"); drag = [drag[0], e.clientY]; touched = true; }
  };
  const up = () => { drag = null; };
  const wheel = (e: WheelEvent) => {
    if (view !== "walk") return;
    e.preventDefault();
    walk(e.deltaY < 0 ? "ArrowUp" : "ArrowDown");
  };
  canvas.addEventListener("pointerdown", down);
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerup", up);
  canvas.addEventListener("pointercancel", up);
  canvas.addEventListener("wheel", wheel, { passive: false });

  const ray = new THREE.Raycaster();
  return {
    setView(next) { touched = false; setView(next); },
    key(key) {
      if (key === "0") { touched = false; setView(view); return true; }
      if (view === "walk") {
        const handled = walk(key);
        touched ||= handled;
        return handled;
      }
      const offset = camera.position.clone().sub(controls.target);
      if (key === "+" || key === "=" || key === "-") {
        camera.position.copy(controls.target).add(offset.multiplyScalar(key === "-" ? 1.25 : 0.8));
      } else {
        const right = new THREE.Vector3().setFromMatrixColumn(camera.matrix, 0).setY(0).normalize();
        const ahead = new THREE.Vector3(right.z, 0, -right.x);
        const step = offset.length() * 0.08;
        const pans: Record<string, import("three").Vector3> = {
          ArrowLeft: right.clone().negate(), ArrowRight: right, ArrowUp: ahead, ArrowDown: ahead.clone().negate(),
        };
        if (!pans[key]) return false;
        const by = pans[key].clone().multiplyScalar(step);
        camera.position.add(by);
        controls.target.add(by);
      }
      touched = true;
      controls.update();
      invalidate();
      return true;
    },
    pick(clientX, clientY) {
      const r = canvas.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1), camera);
      const hit = ray.intersectObjects(machines.map((m) => m.box), false)[0];
      return (hit?.object.userData.machineId as string | undefined) ?? null;
    },
    reveal(machineId) {
      const block = machines.find((m) => m.block.machineId === machineId)?.block;
      if (!block || project(block.centre[0], block.height, block.centre[1]).inView) return;
      const [x, z] = block.centre;
      touched = true;
      if (view === "walk") return place({ position: pose().position, target: [x, EYE_M, z] });
      const by = new THREE.Vector3(x, 0, z).sub(controls.target);
      camera.position.add(by);
      controls.target.add(by);
      controls.update();
      invalidate();
    },
    update(live, states, constraintId) {
      for (const m of machines) {
        m.material.color.copy(tones[states.get(m.block.machineId!) ?? "nodata"]);
        m.halo.visible = m.block.machineId === constraintId;
      }
      const byMachine = new Map(live.map((m) => [m.id, m]));
      const liveOf = (itemId: string) => byMachine.get(items.get(itemId)?.machine_id ?? "");
      for (const { link, metres, fill } of links) {
        for (const child of [...fill.children] as import("three").Mesh[]) { child.geometry.dispose(); fill.remove(child); }
        const share = bufferFill(link.buffer_units, liveOf(link.from_item), liveOf(link.to_item))?.share;
        if (share == null) continue;
        const done = along(metres, share).done;
        done.slice(1).forEach((b, i) => {
          const a = done[i];
          const bar = new THREE.Mesh(new THREE.BoxGeometry(Math.hypot(b[0] - a[0], b[1] - a[1]), 0.08, 0.3), surfaces.accent);
          bar.position.set((a[0] + b[0]) / 2, conveyorTop, (a[1] + b[1]) / 2);
          bar.rotation.y = -Math.atan2(b[1] - a[1], b[0] - a[0]);
          fill.add(bar);
        });
      }
      invalidate();
    },
    dispose() {
      watch.disconnect();
      cancelAnimationFrame(frame);
      controls.dispose();
      canvas.removeEventListener("webglcontextlost", onLost);
      scene.traverse((o) => {
        const mesh = o as import("three").Mesh;
        mesh.geometry?.dispose();
        for (const m of [mesh.material].flat()) m?.dispose();
      });
      renderer.dispose();
      renderer.forceContextLoss();
      canvas.remove();
    },
  };
}
