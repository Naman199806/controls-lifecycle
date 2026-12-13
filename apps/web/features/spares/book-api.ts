/** Spares-per-line services. Offline (no API configured) they run on the browser-only mock in ./book-mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { listLines, listMachines } from "@/features/plants/api";
import { bookMock } from "./book-mock";
import { reorderCsv } from "./book-logic";
import type {
  BookLine, BookMachine, Coverage, ImportResult, MachinePart, Movement, PartIn, Reservation, StockIn, StockRow, WhereUsed,
} from "./book-types";

const enc = encodeURIComponent;
const pause = (ms = 80) => new Promise((r) => setTimeout(r, ms));
async function mock<T>(fn: () => T): Promise<T> { await pause(); return fn(); }
const csvForm = (file: File) => { const f = new FormData(); f.append("file", file); return f; };

export const bookApi = {
  async lines(plantId: string): Promise<BookLine[]> {
    if (!API_CONFIGURED) return mock(() => bookMock.lines(plantId));
    return (await listLines(plantId)).map((l) => ({ id: l.id, name: l.name, plant_id: l.plant_id }));
  },
  async machines(lineId: string): Promise<BookMachine[]> {
    if (!API_CONFIGURED) return mock(() => bookMock.machines(lineId));
    return (await listMachines(lineId)).map((m) => ({ id: m.id, name: m.name, line_id: m.line_id, criticality: m.criticality ?? null }));
  },
  parts: (machineId: string): Promise<MachinePart[]> => API_CONFIGURED ? api.get(`/machines/${enc(machineId)}/parts`) : mock(() => bookMock.parts(machineId)),
  addPart: (machineId: string, body: PartIn): Promise<MachinePart> =>
    API_CONFIGURED ? api.post(`/machines/${enc(machineId)}/parts`, { body }) : mock(() => bookMock.addPart(machineId, body)),
  updatePart: (id: string, body: { qty_installed?: number; critical?: boolean }): Promise<MachinePart> =>
    API_CONFIGURED ? api.patch(`/machine-parts/${enc(id)}`, { body }) : mock(() => bookMock.updatePart(id, body)),
  removePart: (id: string): Promise<void> => API_CONFIGURED ? api.delete(`/machine-parts/${enc(id)}`) : mock(() => bookMock.removePart(id)),
  async importParts(machineId: string, file: File): Promise<ImportResult> {
    if (API_CONFIGURED) return api.post(`/machines/${enc(machineId)}/parts/import`, { form: csvForm(file) });
    const text = await file.text(); return mock(() => bookMock.importParts(machineId, text));
  },
  whereUsed: (plantId: string, catalog: string): Promise<WhereUsed[]> =>
    API_CONFIGURED ? api.get(`/plants/${enc(plantId)}/spares/where-used`, { query: { catalog_number: catalog } }) : mock(() => bookMock.whereUsed(catalog)),

  stock: (plantId: string): Promise<StockRow[]> => API_CONFIGURED ? api.get(`/plants/${enc(plantId)}/spares/stock`) : mock(() => bookMock.stock(plantId)),
  setStock: (plantId: string, body: StockIn): Promise<StockRow> =>
    API_CONFIGURED ? api.put(`/plants/${enc(plantId)}/spares/stock`, { body }) : mock(() => bookMock.setStock(plantId, body)),
  async importStock(plantId: string, file: File): Promise<ImportResult> {
    if (API_CONFIGURED) return api.post(`/plants/${enc(plantId)}/spares/stock/import`, { form: csvForm(file) });
    const text = await file.text(); return mock(() => bookMock.importStock(plantId, text));
  },
  movements: (stockId: string): Promise<Movement[]> => API_CONFIGURED ? api.get(`/spares/stock/${enc(stockId)}/movements`) : mock(() => bookMock.movements(stockId)),

  coverage: (lineId: string): Promise<Coverage> => API_CONFIGURED ? api.get(`/lines/${enc(lineId)}/spares/coverage`) : mock(() => bookMock.coverage(lineId)),
  /** The low-stock list is the stock list filtered; the CSV is built in the browser from the same rows. */
  lowCsv: (rows: StockRow[]): string => reorderCsv(rows),

  reserve: (stockId: string, work_order_ref: string, qty: number): Promise<Reservation> =>
    API_CONFIGURED ? api.post(`/spares/stock/${enc(stockId)}/reserve`, { body: { work_order_ref, qty } }) : mock(() => bookMock.reserve(stockId, work_order_ref, qty)),
  release: (id: string): Promise<Reservation> => API_CONFIGURED ? api.post(`/spares/reservations/${enc(id)}/release`) : mock(() => bookMock.release(id)),
  closeOrder: (ref: string): Promise<Reservation[]> => API_CONFIGURED ? api.post(`/work-orders/${enc(ref)}/spares/close`) : mock(() => bookMock.closeOrder(ref)),
  orderReservations: (ref: string): Promise<Reservation[]> => API_CONFIGURED ? api.get(`/work-orders/${enc(ref)}/spares`) : mock(() => bookMock.orderReservations(ref)),
  plantReservations: (plantId: string): Promise<Reservation[]> =>
    API_CONFIGURED ? api.get(`/plants/${enc(plantId)}/spares/reservations`) : mock(() => bookMock.plantReservations(plantId, true)),
};
