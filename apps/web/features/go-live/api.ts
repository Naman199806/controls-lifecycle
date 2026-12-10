/** Go-live doctor (brief 138). Platform admins only (scope `admin`). Offline (no API configured) it shows ./mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { mockDoctor } from "./mock";
import type { DoctorReport } from "./types";

export async function getDoctor(): Promise<DoctorReport> {
  if (!API_CONFIGURED) { await new Promise((r) => setTimeout(r, 200)); return mockDoctor(); }
  return api.get<DoctorReport>("/admin/doctor");
}
