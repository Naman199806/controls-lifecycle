"use client";
/** One machine's model on a patch of floor, turned as the line view will draw it, with an arrow pointing to the
 *  front (the bottom edge of the floor plan). Drag to look around. three is imported on mount only; draws on change. */
import { useEffect, useRef, useState } from "react";

interface Pose { turn: number; tipX: number; tipZ: number }
type Show = (pose: Pose) => void;

export function ModelPreview({ data, turnDeg, tipX, tipZ, label }: { data: ArrayBuffer; turnDeg: number; tipX: number; tipZ: number; label: string }) {
  const host = useRef<HTMLDivElement>(null);
  const show = useRef<Show | null>(null);
  const pose = useRef<Pose>({ turn: turnDeg, tipX, tipZ });
  const [error, setError] = useState(false);

  useEffect(() => { pose.current = { turn: turnDeg, tipX, tipZ }; show.current?.(pose.current); }, [turnDeg, tipX, tipZ]);

  useEffect(() => {
    const el = host.current!;
    let gone = false;
    let cleanup = () => {};
    (async () => {
      const THREE = await import("three");
      const { GLTFLoader } = await import("three/addons/loaders/GLTFLoader.js");
      const { OrbitControls } = await import("three/addons/controls/OrbitControls.js");
      const { scene: model } = await new GLTFLoader().parseAsync(data.slice(0), "");
      if (gone) return;
      const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power" });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
      const canvas = renderer.domElement;
      canvas.setAttribute("aria-hidden", "true");
      canvas.style.cssText = "width:100%;height:100%;display:block";
      el.appendChild(canvas);

      const bounds = new THREE.Box3().setFromObject(model);
      const size = bounds.getSize(new THREE.Vector3());
      const material = new THREE.MeshLambertMaterial({ color: 0x8c949e, flatShading: true, side: THREE.DoubleSide });
      model.traverse((o) => {
        const mesh = o as import("three").Mesh;
        if (mesh.isMesh) mesh.material = material;
      });
      const turned = new THREE.Group();
      turned.add(model);
      const radius = Math.max(size.length() / 2, 1e-6);
      const reach = Math.max(size.x, size.y, size.z) / 2;
      const scene = new THREE.Scene();
      scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f98, 2.4));
      const sun = new THREE.DirectionalLight(0xffffff, 1.2);
      sun.position.set(0.4, 1, 0.7);
      const arrow = new THREE.ArrowHelper(new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, radius * 0.01, reach * 1.1), reach * 0.8, 0x2563eb, reach * 0.3, reach * 0.25);
      scene.add(sun, turned, new THREE.GridHelper(reach * 5, 10), arrow);

      const camera = new THREE.PerspectiveCamera(35, 1, radius / 100, radius * 100);
      const dist = (radius / Math.sin((camera.fov * Math.PI) / 360)) * 1.15;
      camera.position.set(1, 0.8, 1.4).normalize().multiplyScalar(dist);
      const controls = new OrbitControls(camera, canvas);
      controls.enablePan = false;
      controls.maxPolarAngle = Math.PI / 2 - 0.03;
      controls.update();

      const render = () => renderer.render(scene, camera);
      controls.addEventListener("change", render);
      show.current = ({ turn, tipX, tipZ }) => {
        // Stand it up, then put its footprint back on the middle of the floor.
        model.position.set(0, 0, 0);
        model.rotation.set((tipX * Math.PI) / 180, 0, (tipZ * Math.PI) / 180, "YXZ");
        turned.rotation.y = 0;
        const box = new THREE.Box3().setFromObject(model);
        const middle = box.getCenter(new THREE.Vector3());
        model.position.set(-middle.x, -box.min.y, -middle.z);
        controls.target.set(0, (box.max.y - box.min.y) / 2, 0);
        controls.update();
        turned.rotation.y = (-turn * Math.PI) / 180;
        render();
      };
      const watch = new ResizeObserver(() => {
        const w = el.clientWidth || 1, h = el.clientHeight || 1;
        renderer.setSize(w, h, false);
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        show.current?.(pose.current);
      });
      watch.observe(el);
      cleanup = () => {
        show.current = null;
        watch.disconnect();
        controls.dispose();
        scene.traverse((o) => (o as import("three").Mesh).geometry?.dispose());
        material.dispose();
        renderer.dispose();
        renderer.forceContextLoss();
        canvas.remove();
      };
    })().catch(() => { if (!gone) setError(true); });
    return () => { gone = true; cleanup(); };
  }, [data]);

  if (error) return <p className="text-sm text-ink-muted">This device cannot show the 3D preview. The model is still on the machine.</p>;
  return (
    <div ref={host} role="img" aria-label={label} data-model-preview data-turn={turnDeg} data-tip={`${tipX},${tipZ}`}
      className="relative h-64 w-full cursor-grab touch-none overflow-hidden rounded-md border border-line bg-surface-sunken" />
  );
}
