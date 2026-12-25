/** The sizes of the line's machines, their shapes and the approved areas, read once when the editor opens. A person who
 *  may change the layout has the unread data sheets read then too. */
import { useCallback, useEffect, useRef, useState } from "react";
import { getAreas, type SavedAreas } from "@/features/line-map/areas-api";
import { getLineShapes } from "@/features/machine-models/shape-api";
import type { Shape } from "@/features/machine-models/shape";
import type { MachineRef } from "./logic";
import type { MachineSize } from "./sizes";
import { listSizes, readDataSheets, type MachineSizes } from "./sizes-api";

export function useSizes(lineId: string, machines: readonly MachineRef[], editable: boolean) {
  const [list, setList] = useState<MachineSize[]>([]);
  const [shapes, setShapes] = useState<ReadonlyMap<string, Shape | null>>(new Map());
  const [areas, setAreas] = useState<SavedAreas["areas"]>([]);
  const [error, setError] = useState<unknown>(null);
  const wanted = useRef<Promise<MachineSize[]> | null>(null);

  const read = useCallback(async (): Promise<MachineSize[]> => {
    const got: MachineSizes = await listSizes(lineId, machines);
    if (!editable || !got.unread_data_sheets) return got.machines;
    return (await readDataSheets(lineId).catch(() => got)).machines;
  }, [lineId, machines, editable]);

  useEffect(() => {
    wanted.current = read().then((got) => { setList(got); return got; }, (e) => { setError(e); return []; });
    void getLineShapes(machines).then(setShapes);
    // Without approved areas the list is simply not grouped.
    getAreas(lineId).then((a) => setAreas(a.areas), () => {});
  }, [lineId, machines, read]);

  /** The sizes once they are here: a machine pressed early still lands at its real size. */
  const ready = useCallback(async () => new Map((await (wanted.current ?? read())).map((s) => [s.machine_id, s])), [read]);
  return { list, shapes, areas, error, ready };
}
