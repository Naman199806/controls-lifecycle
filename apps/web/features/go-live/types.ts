/** Go-live doctor (brief 138). Mirrors DoctorReportOut in services/api/src/api/routes/doctor.py. */
export interface DoctorCheck { key: string; name: string; ok: boolean; detail: string; fix: string | null }
export interface DoctorReport { ok: boolean; passed: number; failed: number; checks: DoctorCheck[] }
