/**
 * Stable, UUID-shaped ids for offline mock records. The same parts always give the same id, so links
 * such as `/devices/<id>` survive a reload and never carry a tag name. Not random and not secret:
 * display-only ids for the mock db (the API issues real UUIDv7 ids).
 */

/** 32-bit FNV-1a over a string, with a seed so four passes give 128 bits. */
function fnv1a(text: string, seed: number): number {
  let h = (0x811c9dc5 ^ seed) >>> 0;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h >>> 0;
}

/** Deterministic id in UUID layout (version nibble 8 = custom, RFC 4122 variant). */
export function stableId(...parts: string[]): string {
  const key = parts.join("␟");
  const hex = [0, 1, 2, 3].map((i) => fnv1a(key, i * 0x9e3779b9).toString(16).padStart(8, "0")).join("");
  const variant = ((parseInt(hex[16], 16) & 0x3) | 0x8).toString(16);
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-8${hex.slice(13, 16)}-${variant}${hex.slice(17, 20)}-${hex.slice(20, 32)}`;
}

/** Id of a mock stored device: one per (machine, device name), like the API's unique key. */
export function mockDeviceId(machineId: string, deviceName: string): string {
  return stableId("device", machineId, deviceName);
}

export const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
