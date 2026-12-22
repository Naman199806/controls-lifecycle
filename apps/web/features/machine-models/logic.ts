/** Which machine models to fetch, and at what level of detail (0 is finest, 2 lightest). */
export interface ModelRow { machine_id: string; lods: ReadonlyArray<unknown>; turn_deg?: number; tip_x_deg?: number; tip_z_deg?: number; built_at?: string | null }

/** The listed machines that are on the line and have a converted model. */
export function withModel<T extends ModelRow>(rows: ReadonlyArray<T>, machineIds: ReadonlyArray<string>): T[] {
  const onLine = new Set(machineIds);
  return rows.filter((r) => onLine.has(r.machine_id) && r.lods.length > 0);
}

/** A line is seen from a distance: the middle level, and the lightest once there are many (about 1 MB each
 *  for 8 machines at most, 0.3 MB beyond). */
export function lodFor(count: number): number {
  return count > 8 ? 2 : 1;
}
