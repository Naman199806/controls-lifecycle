/**
 * Device links use the stored device id (`/devices/<id>`), never the tag name: tag names repeat across
 * machines ("Local" is on every ControlLogix rack) and may hold characters that read badly in a URL.
 * Pure helpers so they can be unit-tested; the page passes `getDevice` from ./api.
 */
import { UUID_RE } from "../../lib/mock-ids";
import type { Device, StoredDevice } from "../../lib/types";

export const deviceHref = (id: string): string => `/devices/${encodeURIComponent(id)}`;

export interface DeviceRef {
  /** The stored device when `ref` is its id; null for an older tag-name link. */
  stored: StoredDevice | null;
  /** Tag name to show and to look up in this session's installed base. */
  name: string;
}

const isNotFound = (e: unknown) => typeof e === "object" && e !== null && (e as { status?: number }).status === 404;

/** Resolve a `/devices/<ref>` param. Ids resolve through `get`; anything else (old links) is a tag name. */
export async function resolveDeviceRef(ref: string, get: (id: string) => Promise<StoredDevice>): Promise<DeviceRef> {
  if (UUID_RE.test(ref)) {
    try {
      const stored = await get(ref);
      return { stored, name: stored.device.name };
    } catch (e) {
      if (!isNotFound(e)) throw e;
    }
  }
  return { stored: null, name: ref };
}

const key = (name: string, catalog: string) => `${name}␟${catalog}`;

/** name + catalog number -> stored device id, first stored match wins (for lists of unsaved Device rows). */
export function buildDeviceIndex(stored: StoredDevice[]): Map<string, string> {
  const out = new Map<string, string>();
  for (const s of stored) {
    const k = key(s.device.name, s.device.catalog_number);
    if (!out.has(k)) out.set(k, s.id);
  }
  return out;
}

/** Link for a device row that may not be stored yet: its stored id when known, else null (no link). */
export function storedIdFor(index: Map<string, string>, d: Pick<Device, "name" | "catalog_number">): string | null {
  return index.get(key(d.name, d.catalog_number)) ?? null;
}
