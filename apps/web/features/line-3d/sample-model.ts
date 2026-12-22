/** A made-up machine model for the offline build (no API configured): a body, a tank and a spout as one small GLB,
 *  standing in for a converted CAD model (brief 314). Sample data, built in code so no binary file is committed. */
type Cuboid = [x: number, y: number, z: number, w: number, h: number, d: number];

const PARTS: Cuboid[] = [[0, 0, 0, 3, 1.2, 3], [0.6, 1.2, 0.6, 1.8, 1.4, 1.8], [3, 0.7, 1.2, 0.5, 0.3, 0.6]];
const FACES = [0, 2, 1, 1, 2, 3, 4, 5, 6, 5, 7, 6, 0, 1, 4, 1, 5, 4, 2, 6, 3, 3, 6, 7, 0, 4, 2, 2, 4, 6, 1, 3, 5, 3, 7, 5];

export function sampleModelGlb(): ArrayBuffer {
  const positions = PARTS.flatMap(([x, y, z, w, h, d]) =>
    Array.from({ length: 8 }, (_, i) => [x + (i & 1 ? w : 0), y + (i & 2 ? h : 0), z + (i & 4 ? d : 0)]).flat());
  const indices = PARTS.flatMap((_, n) => FACES.map((i) => i + n * 8));
  const points = positions.length / 3;
  const axis = (k: number) => positions.filter((_, i) => i % 3 === k);
  const vertexBytes = positions.length * 4, indexBytes = indices.length * 2;
  const binBytes = vertexBytes + indexBytes + (indexBytes % 4);

  const json = JSON.stringify({
    asset: { version: "2.0", generator: "Racklore sample model" }, scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 }, indices: 1 }] }],
    buffers: [{ byteLength: binBytes }],
    bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: vertexBytes }, { buffer: 0, byteOffset: vertexBytes, byteLength: indexBytes }],
    accessors: [
      { bufferView: 0, componentType: 5126, count: points, type: "VEC3", min: [0, 1, 2].map((k) => Math.min(...axis(k))), max: [0, 1, 2].map((k) => Math.max(...axis(k))) },
      { bufferView: 1, componentType: 5123, count: indices.length, type: "SCALAR" },
    ],
  });
  const text = new TextEncoder().encode(json.padEnd(Math.ceil(json.length / 4) * 4, " "));

  const out = new ArrayBuffer(12 + 8 + text.length + 8 + binBytes);
  const view = new DataView(out);
  [0x46546c67, 2, out.byteLength, text.length, 0x4e4f534a].forEach((v, i) => view.setUint32(i * 4, v, true));
  new Uint8Array(out, 20).set(text);
  const bin = 20 + text.length;
  view.setUint32(bin, binBytes, true);
  view.setUint32(bin + 4, 0x004e4942, true);
  positions.forEach((v, i) => view.setFloat32(bin + 8 + i * 4, v, true));
  indices.forEach((v, i) => view.setUint16(bin + 8 + vertexBytes + i * 2, v, true));
  return out;
}
