/** The three.js side of the plant in 3D (brief 342): a plate for each line, its machines and conveyors as blocks, in a
 *  handful of draw calls however many lines there are. Draws only when something changed. Read-only. */
import { fitPose, PITCH } from "../line-3d/fit";
import { MAP_STATES, type MapState } from "../line-map/state";
import type { Pose, Vec3 } from "../line-3d/scene";
import type { Box3, PlantScene } from "./scene3d";

export interface PlantStage {
  /** Each line's plate takes the colour the 2D map gives its state; the label says the same in words. */
  colours(byLine: ReadonlyMap<string, MapState>): void;
  key(key: string): boolean;
  dispose(): void;
}

export async function createPlantStage(host: HTMLElement, scene3: PlantScene, { onFrame, onLost }: {
  onFrame: (at: ReadonlyMap<string, { x: number; y: number }>, camera: Pose, calls: number, size: { width: number; height: number }) => void;
  onLost: () => void;
}): Promise<PlantStage> {
  const THREE = await import("three");
  const { OrbitControls } = await import("three/addons/controls/OrbitControls.js");
  // No antialiasing: it tripled the frame time of this wide picture in software drawing, and blocks seen from above need none.
  const renderer = new THREE.WebGLRenderer({ antialias: false, alpha: true, powerPreference: "low-power" });
  const sharp = Math.min(window.devicePixelRatio || 1, 1.25);
  renderer.setPixelRatio(sharp);
  const canvas = renderer.domElement;
  canvas.setAttribute("aria-hidden", "true");
  canvas.style.cssText = "width:100%;height:100%;display:block";
  host.appendChild(canvas);
  canvas.addEventListener("webglcontextlost", onLost);

  // Colours come from the design tokens of the classes the 2D map uses (any CSS colour syntax, read back as RGB).
  const paint = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
  const tones = new Map(Object.entries(MAP_STATES).map(([state, s]) => {
    const probe = document.createElement("div");
    probe.className = s.box;
    host.appendChild(probe);
    paint.clearRect(0, 0, 1, 1);
    paint.fillStyle = getComputedStyle(probe).borderTopColor;
    paint.fillRect(0, 0, 1, 1);
    probe.remove();
    const [r, g, b] = paint.getImageData(0, 0, 1, 1).data;
    return [state as MapState, new THREE.Color().setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace)];
  }));

  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f98, 2.4));
  const sun = new THREE.DirectionalLight(0xffffff, 1.2);
  sun.position.set(0.4, 1, 0.7);
  scene.add(sun);
  const unit = new THREE.BoxGeometry(1, 1, 1);
  const put = new THREE.Object3D();
  const boxes = (list: ReadonlyArray<Box3>, y: number, height: number, colour: number) => {
    const mesh = new THREE.InstancedMesh(unit, new THREE.MeshLambertMaterial({ color: colour }), Math.max(1, list.length));
    mesh.count = list.length;
    list.forEach((b, i) => {
      put.position.set(b.x, y + height / 2, b.z);
      put.scale.set(b.w, height, b.d);
      put.updateMatrix();
      mesh.setMatrixAt(i, put.matrix);
    });
    scene.add(mesh);
    return mesh;
  };
  const plates = boxes(scene3.lines, -0.3, 0.3, 0xffffff);
  boxes(scene3.lines.flatMap((l) => l.conveyors), 0, 0.9, 0x8a929c);
  boxes(scene3.lines.flatMap((l) => l.machines), 0, 2.2, 0xd5d9de);
  host.dataset.machines = String(scene3.lines.reduce((n, l) => n + l.machines.length, 0));

  const camera = new THREE.PerspectiveCamera(45, 1, 0.5, 5000);
  const controls = new OrbitControls(camera, canvas);
  controls.screenSpacePanning = false;
  controls.maxPolarAngle = Math.PI / 2 - 0.03;
  const corners = scene3.lines.flatMap((l): Vec3[] => [-1, 1].flatMap((i) => [-1, 1].map((j): Vec3 => [l.x + (i * l.w) / 2, 0, l.z + (j * l.d) / 2])));
  let size = { width: 0, height: 0 }, frame = 0, touched = false;
  const pose = (): Pose => ({ position: camera.position.toArray(), target: controls.target.toArray() });
  const draw = () => {
    frame = 0;
    renderer.render(scene, camera);
    onFrame(new Map(scene3.lines.map((l) => {
      const p = new THREE.Vector3(l.x, 2.2, l.z).project(camera);
      return [l.id, { x: ((p.x + 1) / 2) * size.width, y: ((1 - p.y) / 2) * size.height }];
    })), pose(), renderer.info.render.calls, size);
  };
  const invalidate = () => { if (!frame) frame = requestAnimationFrame(draw); };
  // While the view moves the picture is drawn coarse (a wide picture drawn in software is all fill), then sharp again.
  let still: ReturnType<typeof setTimeout> | undefined;
  const moved = () => {
    if (renderer.getPixelRatio() === sharp) renderer.setPixelRatio(sharp * 0.5);
    clearTimeout(still);
    still = setTimeout(() => { renderer.setPixelRatio(sharp); invalidate(); }, 250);
    invalidate();
  };
  const fit = () => {
    const at = fitPose(corners.length ? corners : [[0, 0, 0]], size, { yawDeg: 0, pitchDeg: PITCH.orbit });
    camera.position.set(...at.position);
    controls.target.set(...at.target);
    controls.update();
    invalidate();
  };
  controls.addEventListener("change", moved);
  controls.addEventListener("start", () => { touched = true; });
  const resize = () => {
    const width = host.clientWidth || 1, height = host.clientHeight || 1;
    if (width === size.width && height === size.height) return;
    size = { width, height };
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    if (touched) invalidate();
    else fit();
  };
  const watch = new ResizeObserver(resize);
  watch.observe(host);
  resize();

  return {
    colours(byLine) {
      scene3.lines.forEach((l, i) => plates.setColorAt(i, tones.get(byLine.get(l.id) ?? "nodata")!));
      if (plates.instanceColor) plates.instanceColor.needsUpdate = true;
      invalidate();
    },
    key(key) {
      if (key === "0") { touched = false; fit(); return true; }
      const offset = camera.position.clone().sub(controls.target);
      if (key === "+" || key === "=" || key === "-") camera.position.copy(controls.target).add(offset.multiplyScalar(key === "-" ? 1.25 : 0.8));
      else {
        const by: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
        if (!by[key]) return false;
        const step = offset.length() * 0.08;
        for (const v of [camera.position, controls.target]) { v.x += by[key][0] * step; v.z += by[key][1] * step; }
      }
      touched = true;
      controls.update();
      invalidate();
      return true;
    },
    dispose() {
      watch.disconnect();
      cancelAnimationFrame(frame);
      clearTimeout(still);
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
