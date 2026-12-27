/** The three.js side of the 3D line view (brief 312): the published footprints raised to their height. A machine is its
 *  own model, else a simple shape of its kind, else a plain block, all in neutral colours; its state (the 2D map's) is
 *  on a stack light and an outline on the floor, with the word on its label (brief 338). three is imported when this is
 *  first called, so it stays out of every other page. It draws only when something changed (a shop-floor tablet should
 *  not warm up for a still picture), and in a number of draw calls that does not grow with the line (brief 318): shapes
 *  of one material are merged, repeated ones are instanced. Around them (brief 339): the walls, guarding, doors,
 *  columns and aisles the layout or floor plan has, and conveyors with belt, rails and legs. A capable device gets a
 *  concrete floor with soft shadows painted once; walls and tall machines in the way of what is looked at fade. Read-only. */
import { along, bufferFill, linkPath, type Point } from "../line-map/geometry";
import { MAP_STATES, type MapState } from "../line-map/state";
import type { LiveMachine } from "../live/types";
import type { Layout } from "../line-map/types";
import type { LineModel } from "../machine-models/api";
import type { Shape } from "../machine-models/shape";
import { getLineShapes } from "../machine-models/shape-api";
import { paintFloor } from "./floor";
import { advance, itemsOn, MAX_ITEMS, perItem, spacingFor, type BeltFlow } from "./motion";
import { blocks, cameraFor, EYE_M, fitModel, floorOf, FOV_DEG, modelYaw, quarter, pixelRatio, walkStep, type Block, type Pose, type Vec3, type ViewName } from "./scene";
import { fitLine, fitPoints, fitPose, frameMax, PITCH, topOfBlock } from "./fit";
import { solidsOf, walkClear } from "./walk";
import { frameOf, PARTS, placeShape, type Frame } from "./shapes";
import { beltPieces, belts, blocksSight, layoutSurrounds, LOOKS, surroundPieces, type Box, type LookName, type Material, type Piece, type Surround } from "./surroundings";

/** A machine this tall or taller fades when it is in the way (brief 339). */
const TALL_M = 2;
/** With nothing chosen, what is this near the middle of the picture is part of what is looked at, not in its way. */
const MIDDLE_M = 3;
/** Floor around the drawing, so nothing stands on the edge. */
const MARGIN_M = 4;
/** The belts move at most this often: enough for product to glide, easy on a tablet (brief 341). */
const MOTION_MS = 33;

/** Where a machine is on the screen, in px inside the view: above it (its label) and its middle (hover and tap). */
export interface Spot { x: number; y: number; bodyX: number; bodyY: number; inView: boolean }

export interface Moving {
  belts: ReadonlyArray<BeltFlow>;
  /** Times real time (a replay). */
  speed: number;
  /** False: everything stands (paused, reduced motion, a weak device). */
  animate: boolean;
}

export interface Stage {
  /** Product on the belts and buffer levels, from measured readings only; null: none is shown. */
  flow(next: Moving | null): void;
  update(machines: ReadonlyArray<LiveMachine>, states: ReadonlyMap<string, MapState>, constraintId: string | null): void;
  setView(view: ViewName): void;
  /** Put the camera here (a step of a flight to an area or a machine, brief 340), and where it is now. */
  goTo(pose: Pose): void;
  pose(): Pose;
  /** Arrow keys, + and -, 0. False when the key is not one of them. */
  key(key: string): boolean;
  /** The machine under a screen point, or null. */
  pick(clientX: number, clientY: number): string | null;
  /** Where on a machine a screen point is, in the scene's metres, or null. */
  pickPoint(clientX: number, clientY: number): { machineId: string; point: Vec3 } | null;
  /** The camera that has these machines and their labels in the picture, at the line's angle (brief 342). */
  fitting(machineIds: ReadonlyArray<string>): Pose;
  /** The machines the person is looking at (none: the middle of the picture); what stands in the way fades. */
  lookAt(machineIds: ReadonlyArray<string>): void;
  /** Bring a machine into view (keyboard focus on one that is off screen or behind the camera). */
  reveal(machineId: string): void;
  dispose(): void;
}

export async function createStage(host: HTMLElement, { layout, models, light, look: lookName, plan, shapes: known, onFrame, onLost }: {
  layout: Layout;
  look: LookName;
  /** Walls, columns and the like read from the floor plan behind the layout. */
  plan: ReadonlyArray<Surround>;
  /** A weak device: no smoothing of edges, fewer pixels from the start, and plain blocks for the shapes. */
  light: boolean;
  models: ReadonlyMap<string, LineModel>;
  /** Each machine's shape, where the caller has it already (the editor redraws often, brief 353). */
  shapes?: ReadonlyMap<string, Shape | null>;
  /** After every drawing; `calls` is how many draw calls it took. */
  onFrame: (spots: ReadonlyMap<string, Spot>, camera: Pose, calls: number) => void;
  onLost: () => void;
}): Promise<Stage> {
  const THREE = await import("three");
  const { OrbitControls } = await import("three/addons/controls/OrbitControls.js");
  const { mergeGeometries } = await import("three/addons/utils/BufferGeometryUtils.js");

  const renderer = new THREE.WebGLRenderer({ antialias: !light, alpha: true, powerPreference: "low-power" });
  let ratio = pixelRatio({
    dpr: window.devicePixelRatio, light, touch: window.matchMedia("(pointer: coarse)").matches,
    memoryGb: (navigator as { deviceMemory?: number }).deviceMemory, cores: navigator.hardwareConcurrency,
  });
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

  const look = LOOKS[lookName];
  const NEUTRAL = { body: look.body, steel: look.steel, dark: look.dark };
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f98, 2.4));
  const sun = new THREE.DirectionalLight(0xffffff, 1.2);
  sun.position.set(0.4, 1, 0.7);
  scene.add(sun);

  const floor = floorOf(layout);
  if (light) {
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(floor.width, floor.depth), surfaces.floor);
    ground.rotation.x = -Math.PI / 2;
    ground.position.set(floor.centre[0], -0.01, floor.centre[1]);
    const span = Math.ceil(Math.max(floor.width, floor.depth));
    const grid = new THREE.GridHelper(span, span, colour("bg-line-strong", "backgroundColor"), colour("bg-line", "backgroundColor"));
    grid.position.set(span / 2, -0.005, span / 2);
    scene.add(ground, grid);
  }

  const raise = (block: Block) => {
    const shape = new THREE.Shape(block.ring.map(([x, z]) => new THREE.Vector2(x, z)));
    const geometry = new THREE.ExtrudeGeometry(shape, { depth: block.height, bevelEnabled: false });
    geometry.rotateX(Math.PI / 2).translate(0, block.height, 0);
    return geometry;
  };
  /** Many shapes of one material as one draw call; the parts are freed. */
  const merged = (parts: import("three").BufferGeometry[]) => {
    const whole = parts.length ? mergeGeometries(parts) : null;
    for (const part of parts) part.dispose();
    return whole;
  };

  // What stands around the line. The weak device keeps plain conveyor blocks and no floor plan walls.
  const surrounds = [...layoutSurrounds(layout), ...(light ? [] : plan)];
  const beltways = light ? [] : belts(layout);
  const asPieces = new Set([...surrounds, ...beltways].map((s) => s.itemId));
  const all = blocks(layout).filter((b) => !asPieces.has(b.id));
  const outlines: import("three").BufferGeometry[] = [];
  const outline = (geometry: import("three").BufferGeometry) => outlines.push(new THREE.EdgesGeometry(geometry, 30));
  // On the painted floor the zones are part of the paint.
  for (const kind of light ? (["conveyor", "zone"] as const) : (["conveyor"] as const)) {
    const parts = all.filter((b) => b.kind === kind).map(raise);
    parts.forEach(outline);
    const whole = merged(parts);
    if (whole) scene.add(new THREE.Mesh(whole, surfaces[kind]));
  }

  const unit = new THREE.BoxGeometry(1, 1, 1);
  const place3 = new THREE.Object3D();
  const set = (mesh: import("three").InstancedMesh, i: number, x: number, y: number, z: number, w: number, h: number, d: number, turn = 0) => {
    place3.position.set(x, y, z);
    place3.scale.set(w, h, d);
    place3.rotation.set(0, turn, 0);
    place3.updateMatrix();
    mesh.setMatrixAt(i, place3.matrix);
  };
  /** Things that fade when in the way: where each is, and how to take it out of the picture and put it back. */
  const fadeable: { box: Box; machineId?: string; show: (on: boolean) => void }[] = [];
  const lambert = (color: number, extra: import("three").MeshLambertMaterialParameters = {}) =>
    new THREE.MeshLambertMaterial({ color: new THREE.Color(color), ...extra });
  // One instanced mesh for each material, however long the walls and conveyors are.
  const pieces = [...surrounds.flatMap(surroundPieces), ...beltways.flatMap(beltPieces)];
  const groups: [Material[], () => import("three").Material][] = [
    [["wall"], () => lambert(look.wall)], [["door"], () => lambert(look.door)], [["post", "rail", "leg"], () => lambert(look.rail)],
    [["mesh"], () => lambert(look.rail, { transparent: true, opacity: 0.3, depthWrite: false })],
    [["line"], () => new THREE.MeshBasicMaterial({ color: new THREE.Color(look.line) })], [["belt"], () => lambert(look.belt)],
  ];
  for (const [materials, material] of groups) {
    const own = pieces.filter((p) => materials.includes(p.material));
    if (!own.length) continue;
    const mesh = new THREE.InstancedMesh(unit, material(), own.length);
    const put = (p: Piece, i: number, on = true) => set(mesh, i, p.x, p.y + p.h / 2, p.z, on ? p.w : 0, on ? p.h : 0, on ? p.d : 0, p.yaw);
    own.forEach((p, i) => {
      put(p, i);
      if (p.material === "wall" || p.material === "door" || p.material === "mesh") {
        fadeable.push({ box: p, show: (on) => { put(p, i, on); mesh.instanceMatrix.needsUpdate = true; } });
      }
    });
    scene.add(mesh);
  }
  host.dataset.surrounds = [...new Set(surrounds.map((s) => s.kind))].sort()
    .map((kind) => `${kind}:${surrounds.filter((s) => s.kind === kind).length}`).join(",");
  host.dataset.belts = String(beltways.length);

  // Each machine keeps its own box out of the scene, for hover and tap, also when a model is drawn in its place.
  const picking = new THREE.MeshBasicMaterial();
  const machines = all.flatMap((block) => {
    if (!block.machineId) return [];
    const box = new THREE.Mesh(raise(block), picking);
    box.userData.machineId = block.machineId;
    return [{ block, box }];
  });

  // The machines' own models (brief 314), placed and turned, then drawn together in one plain material.
  const modelled = new Set<string>();
  const shapes: import("three").BufferGeometry[] = [];
  const modelRuns = new Map<import("three").BufferGeometry, string>();
  if (models.size) {
    const { GLTFLoader } = await import("three/addons/loaders/GLTFLoader.js");
    await Promise.all(machines.map(async ({ block }) => {
      const data = models.get(block.machineId!);
      if (!data) return;
      try {
        const { scene: model } = await new GLTFLoader().parseAsync(data.glb.slice(0), "");
        // Stood up first (z, then x), then turned to face its way.
        model.rotation.set(quarter(data.tipX), modelYaw(block.rotationDeg, data.turnDeg), quarter(data.tipZ), "YXZ");
        const bounds = new THREE.Box3().setFromObject(model);
        const fit = fitModel({ min: bounds.min.toArray(), max: bounds.max.toArray() }, block);
        const holder = new THREE.Group();
        holder.add(model);
        holder.scale.setScalar(fit.scale);
        holder.position.set(...fit.position);
        holder.updateMatrixWorld(true);
        model.traverse((o) => {
          const mesh = o as import("three").Mesh;
          if (!mesh.isMesh) return;
          const flat = mesh.geometry.index ? mesh.geometry.toNonIndexed() : mesh.geometry.clone();
          for (const name of Object.keys(flat.attributes)) if (name !== "position") flat.deleteAttribute(name);
          shapes.push(flat.applyMatrix4(mesh.matrixWorld));
          modelRuns.set(flat, block.machineId!);
          mesh.geometry.dispose();
          for (const m of [mesh.material].flat()) m.dispose();
        });
        modelled.add(block.machineId!);
      } catch {
        // An unreadable model keeps the box.
      }
    }));
  }
  /** A machine's run of vertices in a merged mesh: collapsed to a point to take it out, then put back. */
  const runShow = (geometry: import("three").BufferGeometry, from: number, count: number) => {
    const position = geometry.attributes.position as import("three").BufferAttribute;
    const own = (position.array as Float32Array).slice(from * 3, (from + count) * 3);
    return (on: boolean) => {
      if (on) (position.array as Float32Array).set(own, from * 3);
      else for (let v = from; v < from + count; v++) position.setXYZ(v, own[0], own[1], own[2]);
      position.needsUpdate = true;
    };
  };
  const modelSpans: [string, number, number][] = [];
  let reached = 0;
  for (const part of shapes) {
    const count = part.attributes.position.count;
    modelSpans.push([modelRuns.get(part)!, reached, count]);
    reached += count;
  }
  const whole = merged(shapes);
  // No normals in these files, so faces are shaded flat; thin shells are seen from both sides.
  if (whole) scene.add(new THREE.Mesh(whole, lambert(look.model, { flatShading: true, side: THREE.DoubleSide })));

  // Without a model: a shape of its kind (brief 338), one instanced mesh per kind; a weak device keeps plain blocks.
  const names = new Map(layout.items.flatMap((i) => (i.machine_id ? [[i.machine_id, i.machine_name ?? i.label] as const] : [])));
  const chosen = light ? new Map<string, Shape | null>()
    : known ?? await getLineShapes(machines.map(({ block }) => ({ id: block.machineId!, name: names.get(block.machineId!)! })));
  const frames = new Map<string, Frame>(machines.map(({ block }) => [block.machineId!, frameOf(block.ring, block.rotationDeg)]));
  /** One colour on every corner of a part, so parts of many colours merge into one geometry. */
  const tinted = (geometry: import("three").BufferGeometry, hex: number) => {
    const tone = new THREE.Color(hex), count = geometry.attributes.position.count;
    const values = new Float32Array(count * 3);
    for (let v = 0; v < count; v++) tone.toArray(values, v * 3);
    geometry.deleteAttribute("uv");
    return geometry.setAttribute("color", new THREE.BufferAttribute(values, 3));
  };
  const shapeGeometry = (shape: Shape) => merged(PARTS[shape].map(({ solid, tone, at, size, tilt = 0 }) => {
    const geometry = solid === "box" ? new THREE.BoxGeometry(1, 1, 1) : new THREE.CylinderGeometry(0.5, 0.5, 1, 12);
    if (solid === "roll") geometry.rotateX(Math.PI / 2);
    geometry.scale(...size).rotateZ(tilt).translate(...at);
    return tinted(geometry, NEUTRAL[tone]);
  }))!;

  const unmodelled = machines.filter((m) => !modelled.has(m.block.machineId!));
  const kinds = new Map<Shape, typeof machines>();
  for (const m of unmodelled) {
    const shape = chosen.get(m.block.machineId!);
    if (shape) kinds.set(shape, [...(kinds.get(shape) ?? []), m]);
  }
  const shaped = new THREE.MeshLambertMaterial({ vertexColors: true });
  const instances = [...kinds].map(([shape, members]) => {
    const mesh = new THREE.InstancedMesh(shapeGeometry(shape), shaped, members.length);
    members.forEach(({ block }, i) => {
      const frame = frames.get(block.machineId!)!;
      const lies = placeShape(shape, frame);
      set(mesh, i, frame.centre[0], 0, frame.centre[1], lies.width, block.height, lies.depth, lies.yaw);
    });
    scene.add(mesh);
    return { mesh, members };
  });

  // The rest are plain blocks: one mesh, each machine's run of vertices coloured.
  const boxed = unmodelled.filter((m) => !chosen.get(m.block.machineId!));
  boxed.forEach((m) => outline(m.box.geometry));
  const bodies = merged(boxed.map((m) => m.box.geometry.clone()));
  const runs = new Map<string, [number, number]>();
  let at = 0;
  for (const { block, box } of boxed) {
    const count = box.geometry.attributes.position.count;
    runs.set(block.machineId!, [at, count]);
    at += count;
  }
  const bodyColours = new THREE.BufferAttribute(new Float32Array(at * 3), 3);
  if (bodies) {
    bodies.setAttribute("color", bodyColours);
    scene.add(new THREE.Mesh(bodies, new THREE.MeshLambertMaterial({ vertexColors: true })));
  }
  const lines = merged(outlines);
  if (lines) scene.add(new THREE.LineSegments(lines, edges));

  // Tall machines can fade too; their light and floor outline stay, so the state is never lost.
  const solidBox = (frame: Frame, height: number): Box => ({ x: frame.centre[0], y: 0, z: frame.centre[1], w: frame.width, h: height, d: frame.depth, yaw: frame.yaw });
  for (const { block } of machines) {
    if (block.height < TALL_M) continue;
    const id = block.machineId!;
    const shows = [
      ...instances.flatMap(({ mesh, members }) => members.flatMap((m, i) => {
        if (m.block.machineId !== id) return [];
        const kept = new THREE.Matrix4(), gone = new THREE.Matrix4().makeScale(0, 0, 0);
        mesh.getMatrixAt(i, kept);
        return [(on: boolean) => { mesh.setMatrixAt(i, on ? kept : gone); mesh.instanceMatrix.needsUpdate = true; }];
      })),
      ...(bodies && runs.has(id) ? [runShow(bodies, ...runs.get(id)!)] : []),
      ...modelSpans.filter(([owner]) => owner === id).map(([, from, count]) => runShow(whole!, from, count)),
    ];
    fadeable.push({ box: solidBox(frames.get(id)!, block.height), machineId: id, show: (on) => shows.forEach((s) => s(on)) });
  }
  const ghosts = new THREE.InstancedMesh(unit, lambert(look.wall, { transparent: true, opacity: 0.28, depthWrite: false }), Math.max(1, fadeable.length));
  ghosts.count = 0;
  ghosts.visible = false; // until something is in the way
  ghosts.frustumCulled = false; // they move with the camera
  scene.add(ghosts);

  // The floor and its shadows, painted once from what stands on it (brief 339).
  let texture: import("three").CanvasTexture | null = null;
  if (!light) {
    const standing: Box[] = pieces.filter((p) => p.material !== "line" && p.material !== "mesh" && p.material !== "leg");
    for (const { block } of machines) {
      const frame = frames.get(block.machineId!)!;
      const shape = modelled.has(block.machineId!) ? null : chosen.get(block.machineId!);
      if (!shape) { standing.push(solidBox(frame, block.height)); continue; }
      const lies = placeShape(shape, frame), cos = Math.cos(lies.yaw), sin = Math.sin(lies.yaw);
      for (const { solid, at, size } of PARTS[shape]) {
        const x = at[0] * lies.width, z = at[2] * lies.depth, round = solid === "drum" ? 0.85 : 1;
        standing.push({
          x: frame.centre[0] + x * cos + z * sin, z: frame.centre[1] + z * cos - x * sin, y: (at[1] - size[1] / 2) * block.height,
          w: size[0] * lies.width * round, h: size[1] * block.height, d: size[2] * lies.depth * round, yaw: lies.yaw,
        });
      }
    }
    const area = { x: -MARGIN_M, z: -MARGIN_M, width: floor.width + MARGIN_M * 2, depth: floor.depth + MARGIN_M * 2 };
    texture = new THREE.CanvasTexture(paintFloor(area, look, standing, all.filter((b) => b.kind === "zone").map((b) => b.ring)));
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = Math.min(4, renderer.capabilities.getMaxAnisotropy());
    const slab = new THREE.Mesh(new THREE.PlaneGeometry(area.width, area.depth), new THREE.MeshBasicMaterial({ map: texture }));
    slab.rotation.x = -Math.PI / 2;
    slab.position.set(floor.centre[0], -0.01, floor.centre[1]);
    scene.add(slab);
  }
  host.dataset.shadows = texture && look.shadow ? "painted" : "none";

  // What was drawn, for the browser checks.
  host.dataset.shapes = [...kinds].map(([shape, members]) => `${shape}:${members.length}`).sort().join(",");
  host.dataset.blocks = String(boxed.length);

  // The state: a stack light on a post at the front corner and an outline on the floor, also around a machine's own model.
  const posts = new THREE.InstancedMesh(unit, new THREE.MeshBasicMaterial({ color: NEUTRAL.steel }), machines.length);
  const lamps = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.2, 0.2, 0.4, 10), new THREE.MeshBasicMaterial(), machines.length);
  /** The four strips of a frame around a footprint, `margin` wider than it, as instances from `from`. */
  const ring = (mesh: import("three").InstancedMesh, from: number, { centre, width, depth, yaw }: Frame, margin: number, thick: number, y: number) => {
    const w = width + margin, d = depth + margin, cos = Math.cos(yaw), sin = Math.sin(yaw);
    ([[0, d / 2, w + thick, thick], [0, -d / 2, w + thick, thick], [w / 2, 0, thick, d - thick], [-w / 2, 0, thick, d - thick]] as const)
      .forEach(([x, z, sw, sd], k) => set(mesh, from + k, centre[0] + x * cos + z * sin, y, centre[1] + z * cos - x * sin, sw, 0.03, sd, yaw));
  };
  const outlineStrips = new THREE.InstancedMesh(unit, new THREE.MeshBasicMaterial(), machines.length * 4);
  machines.forEach(({ block }, i) => {
    const frame = frames.get(block.machineId!)!;
    const { centre: [cx, cz], width, depth, yaw } = frame;
    const x = width / 2 - 0.1, z = depth / 2 - 0.1, cos = Math.cos(yaw), sin = Math.sin(yaw);
    const px = cx + x * cos + z * sin, pz = cz + z * cos - x * sin;
    set(posts, i, px, block.height / 2, pz, 0.07, block.height, 0.07);
    set(lamps, i, px, block.height + 0.2, pz, 1, 1, 1);
    ring(outlineStrips, i * 4, frame, 0.35, 0.16, 0.02);
  });
  const halo = new THREE.InstancedMesh(unit, surfaces.accent, 4);
  halo.visible = false;
  halo.frustumCulled = false; // it moves with the constraint
  if (machines.length) scene.add(outlineStrips, posts, lamps);
  scene.add(halo);

  // No data is washed out on a light floor and dimmed on a dark one: never lit like running.
  const day = lookName === "light";
  const neutral = new THREE.Color(NEUTRAL.body), faded = neutral.clone().lerp(new THREE.Color(day ? 0xffffff : look.floor), day ? 0.6 : 0.5);
  const plain = new THREE.Color(1, 1, 1), washed = new THREE.Color().setScalar(day ? 1.35 : 0.55);
  const paintMachines = (states: ReadonlyMap<string, MapState>) => {
    const stateOf = (m: (typeof machines)[number]) => states.get(m.block.machineId!) ?? "nodata";
    machines.forEach((m, i) => {
      const tone = tones[stateOf(m)];
      lamps.setColorAt(i, tone);
      for (let k = 0; k < 4; k++) outlineStrips.setColorAt(i * 4 + k, tone);
      const [from, count] = runs.get(m.block.machineId!) ?? [0, 0];
      const body = stateOf(m) === "nodata" ? faded : neutral; // no data is pale, never lit like running
      for (let v = from; v < from + count; v++) bodyColours.setXYZ(v, body.r, body.g, body.b);
    });
    for (const { mesh, members } of instances) {
      members.forEach((m, i) => mesh.setColorAt(i, stateOf(m) === "nodata" ? washed : plain));
      mesh.instanceColor!.needsUpdate = true;
    }
    bodyColours.needsUpdate = true;
    for (const mesh of [lamps, outlineStrips]) if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  };
  paintMachines(new Map());

  // Conveyors: the direction of each link, and the buffer level on it when one is mapped.
  const items = new Map(layout.items.map((i) => [i.id, i]));
  const conveyorTop = Math.max(0.9, ...[...all.filter((b) => b.kind === "conveyor"), ...beltways].map((b) => b.height)) + 0.06;
  const links = layout.links.flatMap((link) => {
    const path = linkPath(link, items);
    if (!path) return [];
    return [{ link, metres: path.map(([x, y]) => [x / 1000, y / 1000] as Point) }];
  });
  const segments = links.flatMap(({ metres }) => metres.slice(1).flatMap((b, i) =>
    [new THREE.Vector3(metres[i][0], conveyorTop, metres[i][1]), new THREE.Vector3(b[0], conveyorTop, b[1])]));
  // A buffer bar never has more pieces than its link.
  const fills = new THREE.InstancedMesh(unit, surfaces.accent, segments.length / 2);
  fills.count = 0;
  fills.frustumCulled = false; // its pieces move with the levels
  if (links.length) {
    const arrows = new THREE.InstancedMesh(new THREE.ConeGeometry(0.22, 0.5, 4), surfaces.ink, links.length);
    links.forEach(({ metres }, i) => {
      const mid = along(metres, 0.5);
      place3.position.set(mid.at[0], conveyorTop + 0.25, mid.at[1]);
      place3.scale.set(1, 1, 1);
      place3.rotation.set(0, (-mid.deg * Math.PI) / 180, -Math.PI / 2, "YZX");
      place3.updateMatrix();
      arrows.setMatrixAt(i, place3.matrix);
    });
    place3.rotation.set(0, 0, 0, "XYZ");
    scene.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(segments), edges), arrows, fills);
  }

  const putFills = (shares: ReadonlyArray<number | null>) => {
    let n = 0;
    links.forEach(({ metres }, i) => {
      const share = shares[i];
      if (share == null) return;
      const done = along(metres, share).done;
      done.slice(1).forEach((b, k) => {
        const a = done[k];
        set(fills, n++, (a[0] + b[0]) / 2, conveyorTop, (a[1] + b[1]) / 2, Math.hypot(b[0] - a[0], b[1] - a[1]), 0.08, 0.3, -Math.atan2(b[1] - a[1], b[0] - a[0]));
      });
    });
    fills.count = n;
    fills.instanceMatrix.needsUpdate = true;
  };

  const camera = new THREE.PerspectiveCamera(FOV_DEG, 1, 0.1, 5000);
  const controls = new OrbitControls(camera, canvas);
  controls.screenSpacePanning = false;
  let view: ViewName = "orbit";
  let frame = 0;
  let size = { width: 0, height: 0 };

  const pose = (): Pose => ({ position: camera.position.toArray(), target: controls.target.toArray() });
  const project = (x: number, y: number, z: number) => {
    const p = new THREE.Vector3(x, y, z).project(camera);
    return { x: ((p.x + 1) / 2) * size.width, y: ((1 - p.y) / 2) * size.height, inView: p.z < 1 && Math.abs(p.x) <= 1 && Math.abs(p.y) <= 1 };
  };
  let watched: ReadonlyArray<string> = [];
  let gone = new Set<(typeof fadeable)[number]>();
  const fade = () => {
    const at = camera.position.toArray();
    const seen = machines.filter((m) => watched.includes(m.block.machineId!))
      .map(({ block }): [number, number, number] => [block.centre[0], block.height / 2, block.centre[1]]);
    const [tx, ty, tz] = controls.target.toArray();
    const points = seen.length ? seen : [[tx, Math.max(1, ty), tz] as [number, number, number]];
    const inMiddle = ({ x, z, w, d }: Box) => !seen.length && Math.hypot(x - tx, z - tz) < MIDDLE_M + Math.max(w, d) / 2;
    const next = new Set(fadeable.filter((f) => !(f.machineId && watched.includes(f.machineId)) && !inMiddle(f.box) && points.some((p) => blocksSight(at, p, f.box))));
    if (next.size === gone.size && [...next].every((f) => gone.has(f))) return;
    for (const f of gone) if (!next.has(f)) f.show(true);
    for (const f of next) if (!gone.has(f)) f.show(false);
    gone = next;
    let n = 0;
    for (const { box } of gone) set(ghosts, n++, box.x, box.y + box.h / 2, box.z, box.w, box.h, box.d, box.yaw);
    ghosts.count = n;
    ghosts.visible = n > 0;
    ghosts.instanceMatrix.needsUpdate = true;
  };
  // Product on the belts (brief 341): one instanced mesh, moved only by measured rates.
  const product = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.16, 0.16, 0.42, 8), new THREE.MeshLambertMaterial(), MAX_ITEMS);
  product.count = 0;
  product.visible = false;
  product.frustumCulled = false; // it moves along the belts
  scene.add(product);
  const productTone = colour("bg-info", "backgroundColor"), unknownTone = colour("bg-line-strong", "backgroundColor");
  let moving: Moving | null = null, spacing = 1, each = 1, flowed = "";
  /** Metres each belt has moved since the page opened. */
  const travel = new Map<string, number>();
  let movedAt = 0, reported = 0, cost = 0;
  const beltsRun = () => !!moving?.animate && document.visibilityState !== "hidden" && moving.belts.some((b) => b.state === "moving");
  const putProduct = () => {
    let n = 0;
    for (const belt of moving?.belts ?? []) {
      if (belt.state === "empty") continue;
      for (const at of itemsOn(belt.length, spacing, travel.get(belt.linkId) ?? 0)) {
        if (n >= MAX_ITEMS) break;
        const [x, z] = along(belt.path, at / belt.length).at;
        place3.position.set(x, conveyorTop + 0.22, z);
        place3.scale.set(1, 1, 1);
        place3.rotation.set(0, 0, 0);
        place3.updateMatrix();
        product.setMatrixAt(n, place3.matrix);
        product.setColorAt(n++, belt.state === "unknown" ? unknownTone : productTone);
      }
    }
    product.count = n;
    product.visible = n > 0;
    product.instanceMatrix.needsUpdate = true;
    if (product.instanceColor) product.instanceColor.needsUpdate = true;
    host.dataset.items = String(n);
  };
  /** What the browser checks read the drawn rate from. */
  const report = (now: number) => {
    reported = now;
    host.dataset.travel = `${Math.round(now)}|${[...travel].map(([id, m]) => `${id}:${m.toFixed(3)}`).join(",")}`;
  };

  // Slow frames in a row (only counted while the view is moving): draw fewer pixels, the labels stay sharp.
  let last = 0, slow = 0, dirty = false;
  const draw = (now: number) => {
    frame = 0;
    let stepped = false;
    if (beltsRun() && (dirty || now - movedAt >= Math.max(MOTION_MS, cost * 3) - 2)) {
      const seconds = movedAt ? Math.min(1, (now - movedAt) / 1000) : 0;
      movedAt = now;
      for (const belt of moving!.belts) {
        if (belt.state === "moving") travel.set(belt.linkId, (travel.get(belt.linkId) ?? 0) + advance(belt.perMin, moving!.speed, each, spacing, seconds));
      }
      putProduct();
      if (now - reported >= 200) report(now);
      stepped = true;
    }
    if (beltsRun()) frame = requestAnimationFrame(draw);
    if (!dirty && !stepped) return;
    const moved = dirty;
    dirty = false;
    const gap = now - last;
    last = now;
    // A moving view aims at 30 frames a second (brief 342: the picture now fills its frame); belts alone may be slower.
    slow = gap > (moved ? 40 : 50) && gap < 1000 ? slow + 1 : 0;
    if (slow >= 3 && ratio > 0.4) {
      slow = 0;
      ratio = Math.max(0.4, ratio * 0.7);
      renderer.setPixelRatio(ratio);
      renderer.setSize(size.width, size.height, false);
    }
    fade();
    host.dataset.faded = String(gone.size);
    const before = performance.now();
    renderer.render(scene, camera);
    cost = Math.min(150, performance.now() - before);
    // Only the belts moved: the labels stay where they are.
    if (moved) onFrame(new Map(machines.map(({ block }) => {
      const [x, z] = block.centre;
      // The label hangs above everything of the machine that is on screen, stack light included.
      const top = topOfBlock(block, (p) => project(...p), 0.45), body = project(x, block.height / 2, z);
      return [block.machineId!, { x: top.x, y: top.y, bodyX: body.x, bodyY: body.y, inView: project(x, block.height, z).inView || body.inView }];
    })), pose(), renderer.info.render.calls);
  };
  const invalidate = () => { dirty = true; if (!frame) frame = requestAnimationFrame(draw); };
  // A hidden tab stops the belts; coming back they go on from where they stood, without a jump.
  const seenAgain = () => { movedAt = 0; if (document.visibilityState !== "hidden") invalidate(); };
  document.addEventListener("visibilitychange", seenAgain);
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
    place(next === "walk" ? cameraFor(next, floor, size.width / size.height) : fitted(next, drawnBlocks));
  };
  // The line and its labels fill the picture (brief 342); a narrow upright frame sees a long line end on.
  const drawnBlocks = blocks(layout);
  const fitted = (kind: "orbit" | "top", part: ReadonlyArray<Block>): Pose => {
    const { yawDeg } = fitLine(drawnBlocks, size.width, Math.max(size.height, frameMax()), kind);
    return fitPose(fitPoints(part), size, { yawDeg, pitchDeg: PITCH[kind] });
  };
  const solids = solidsOf(layout);

  let touched = false;
  controls.addEventListener("start", () => { touched = true; });
  const resize = () => {
    const width = host.clientWidth || 1, height = host.clientHeight || 1;
    if (width === size.width && height === size.height) return;
    size = { width, height };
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
    const known = walkStep(pose(), key) != null;
    if (known) place(walkClear(pose(), key, solids)); // never through a machine or a wall
    return known;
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
  let shown = "", filled = "";
  const hitAt = (clientX: number, clientY: number) => {
    const r = canvas.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1), camera);
    // What has faded is looked through, so a tap goes to what is seen.
    const hidden = new Set([...gone].map((f) => f.machineId));
    return ray.intersectObjects(machines.filter((m) => !hidden.has(m.block.machineId!)).map((m) => m.box), false)[0];
  };
  return {
    setView(next) { touched = false; setView(next); },
    goTo(next) { touched = true; place(next); },
    pose,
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
    pick: (clientX, clientY) => (hitAt(clientX, clientY)?.object.userData.machineId as string | undefined) ?? null,
    pickPoint(clientX, clientY) {
      const hit = hitAt(clientX, clientY);
      return hit ? { machineId: hit.object.userData.machineId as string, point: hit.point.toArray() } : null;
    },
    fitting(machineIds) {
      const part = drawnBlocks.filter((b) => b.machineId && machineIds.includes(b.machineId));
      return fitted(view === "top" ? "top" : "orbit", part.length ? part : drawnBlocks);
    },
    lookAt(machineIds) {
      watched = machineIds;
      invalidate();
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
      const byMachine = new Map(live.map((m) => [m.id, m]));
      const liveOf = (itemId: string) => byMachine.get(items.get(itemId)?.machine_id ?? "");
      // Once the belts have their readings, buffers are filled from those, with their age checked (brief 341).
      const shares = links.map(({ link }) => (moving ? moving.belts.find((b) => b.linkId === link.id)?.share
        : bufferFill(link.buffer_units, liveOf(link.from_item), liveOf(link.to_item))?.share) ?? null);
      // Every poll brings new objects: draw only when the picture would differ.
      const next = JSON.stringify([machines.map((m) => states.get(m.block.machineId!) ?? "nodata"), constraintId]);
      const levels = JSON.stringify(shares);
      if (next === shown && levels === filled) return;
      shown = next;
      filled = levels;
      paintMachines(states);
      const held = constraintId ? frames.get(constraintId) : undefined;
      halo.visible = !!held;
      if (held) {
        ring(halo, 0, held, 0.95, 0.22, 0.015);
        halo.instanceMatrix.needsUpdate = true;
      }
      putFills(shares);
      invalidate();
    },
    flow(next) {
      const key = JSON.stringify(next && [next.speed, next.animate, next.belts.map((b) => [b.linkId, b.state, b.perMin, b.share])]);
      if (key === flowed) return;
      flowed = key;
      moving = next;
      spacing = spacingFor((next?.belts ?? []).reduce((sum, b) => sum + b.length, 0));
      each = perItem(Math.max(0, ...(next?.belts ?? []).map((b) => b.perMin)), next?.speed ?? 1);
      host.dataset.spacing = spacing.toFixed(3);
      host.dataset.each = String(each);
      host.dataset.motion = beltsRun() ? "moving" : "still";
      if (!beltsRun()) movedAt = 0;
      // Remembered, so the next poll does not draw these levels a second time.
      const shares = links.map(({ link }) => next?.belts.find((b) => b.linkId === link.id)?.share ?? null);
      filled = JSON.stringify(shares);
      putFills(shares);
      putProduct();
      report(movedAt || performance.now());
      invalidate();
    },
    dispose() {
      watch.disconnect();
      document.removeEventListener("visibilitychange", seenAgain);
      cancelAnimationFrame(frame);
      controls.dispose();
      canvas.removeEventListener("webglcontextlost", onLost);
      scene.traverse((o) => {
        const mesh = o as import("three").Mesh;
        mesh.geometry?.dispose();
        for (const m of [mesh.material].flat()) m?.dispose();
      });
      // Not in the scene: the boxes kept for hover and tap.
      for (const m of machines) m.box.geometry.dispose();
      picking.dispose();
      unit.dispose();
      texture?.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      canvas.remove();
    },
  };
}
