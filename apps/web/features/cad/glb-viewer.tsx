"use client";
/** Small three.js GLB viewer: orbit, zoom, fit to the part, edges drawn for a crisp read on a shop-floor screen.
 *  three is imported on mount only, so it stays out of every other page's bundle. Renders on demand. */
import { useEffect, useRef, useState } from "react";

type Props = { data: ArrayBuffer | null; label: string; className?: string };

export function GlbViewer({ data, label, className }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const el = host.current;
    if (!el || !data) return;
    let disposed = false;
    let cleanup = () => {};
    (async () => {
      const THREE = await import("three");
      const { GLTFLoader } = await import("three/addons/loaders/GLTFLoader.js");
      const { OrbitControls } = await import("three/addons/controls/OrbitControls.js");
      if (disposed) return;
      let renderer: import("three").WebGLRenderer;
      try {
        renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
      } catch {
        setError("3D preview needs WebGL, which this browser has turned off. Download the STEP or PDF instead.");
        return;
      }
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      el.appendChild(renderer.domElement);
      renderer.domElement.setAttribute("aria-hidden", "true");
      const scene = new THREE.Scene();
      scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f98, 2.2));
      const sun = new THREE.DirectionalLight(0xffffff, 1.6);
      scene.add(sun);
      const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 100000);
      const controls = new OrbitControls(camera, renderer.domElement);
      controls.enableDamping = false;

      const render = () => renderer.render(scene, camera);
      controls.addEventListener("change", render);

      const gltf = await new GLTFLoader().parseAsync(data.slice(0), "");
      if (disposed) { renderer.dispose(); return; }
      const root = gltf.scene;
      const material = new THREE.MeshStandardMaterial({ color: 0xb9bec6, metalness: 0.35, roughness: 0.55 });
      const edges = new THREE.LineBasicMaterial({ color: 0x30343b });
      root.traverse((o) => {
        const mesh = o as import("three").Mesh;
        if (!mesh.isMesh) return;
        mesh.material = material;
        mesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(mesh.geometry, 30), edges));
      });
      scene.add(root);

      // fit: look from the front-right-top, whatever the file's units
      const box = new THREE.Box3().setFromObject(root);
      const size = box.getSize(new THREE.Vector3());
      const centre = box.getCenter(new THREE.Vector3());
      const radius = Math.max(size.length() / 2, 1e-6);
      const dist = radius / Math.sin((camera.fov * Math.PI) / 360) * 1.05;
      camera.near = dist / 100;
      camera.far = dist * 100;
      camera.position.copy(centre).add(new THREE.Vector3(1, 0.8, 1.2).normalize().multiplyScalar(dist));
      camera.updateProjectionMatrix();
      controls.target.copy(centre);
      sun.position.copy(camera.position);
      controls.update();

      const resize = () => {
        const w = el.clientWidth || 1;
        const h = el.clientHeight || 1;
        renderer.setSize(w, h, false);
        renderer.domElement.style.width = "100%";
        renderer.domElement.style.height = "100%";
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        render();
      };
      const ro = new ResizeObserver(resize);
      ro.observe(el);
      resize();
      cleanup = () => {
        ro.disconnect();
        controls.dispose();
        root.traverse((o) => {
          const m = o as import("three").Mesh;
          if (m.geometry) m.geometry.dispose();
        });
        material.dispose();
        edges.dispose();
        renderer.dispose();
        renderer.domElement.remove();
      };
    })().catch(() => { if (!disposed) setError("The 3D preview could not be shown. Download the STEP or PDF instead."); });
    return () => { disposed = true; cleanup(); };
  }, [data]);

  return (
    <div className={className}>
      <div ref={host} role="img" aria-label={label}
        className="relative h-full w-full cursor-grab touch-none overflow-hidden rounded-md bg-surface-sunken active:cursor-grabbing" />
      {error && <p className="mt-2 text-xs text-ink-muted">{error}</p>}
    </div>
  );
}
