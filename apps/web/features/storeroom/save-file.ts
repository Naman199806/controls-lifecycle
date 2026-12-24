/** Brief 329: save a storeroom CSV to the plant's storeroom (the first one, made if there is none). */
import { api } from "@/lib/api";
import { createStoreroom, listStorerooms } from "@/features/plants/api";

export async function saveStoreroomFile(plantId: string, file: File): Promise<string> {
  const rooms = await listStorerooms(plantId);
  const room = rooms[0] ?? (await createStoreroom(plantId, { name: "Main storeroom" }));
  const form = new FormData();
  form.append("file", file);
  await api.put(`/storerooms/${encodeURIComponent(room.id)}/items`, { form });
  return room.name;
}
