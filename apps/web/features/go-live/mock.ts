/** Sample doctor report for the offline demo: a half-finished setup, so every state shows. Synthetic. */
import type { DoctorCheck, DoctorReport } from "./types";

const ENV: [string, string, boolean, string | null][] = [
  ["APP_ENV", "env APP_ENV", true, null],
  ["DATABASE_URL", "env DATABASE_URL", true, null],
  ["SUPABASE_JWKS_URL", "env SUPABASE_JWKS_URL or SUPABASE_JWT_SECRET", true, null],
  ["SUPABASE_JWT_ISS", "env SUPABASE_JWT_ISS", true, null],
  ["CORS_ORIGINS", "env CORS_ORIGINS", true, null],
  ["PUBLIC_WEB_URL", "env PUBLIC_WEB_URL", true, null],
  ["PUBLIC_API_URL", "env PUBLIC_API_URL or RENDER_EXTERNAL_URL", true, null],
  ["JOBS_MODE", "env JOBS_MODE", true, null],
  ["DOCUMENT_STORE", "env DOCUMENT_STORE", true, null],
  ["S3_BUCKET", "env S3_BUCKET", true, null],
  ["S3_ENDPOINT_URL", "env S3_ENDPOINT_URL", true, null],
  ["S3_REGION", "env S3_REGION", true, null],
  ["S3_ACCESS_KEY_ID", "env S3_ACCESS_KEY_ID", true, null],
  ["S3_SECRET_ACCESS_KEY", "env S3_SECRET_ACCESS_KEY", false, "Same Supabase screen: the Secret access key, shown only once."],
  ["API_KEYS_JSON", "env API_KEYS_JSON", true, null],
];

export function mockDoctor(): DoctorReport {
  const checks: DoctorCheck[] = [
    ...ENV.map(([k, name, ok, fix]) => ({ key: `env:${k}`, name, ok, detail: ok ? `${k === "PUBLIC_API_URL" ? "RENDER_EXTERNAL_URL" : k} set` : "missing", fix })),
    { key: "database", name: "database", ok: true, detail: "connects", fix: null },
    { key: "migrations", name: "migrations", ok: false, detail: "database at 0061, the repo at 0063",
      fix: "Run Actions > deploy-staging with migrate ticked (needs the GitHub secret STAGING_DATABASE_URL)." },
    { key: "jwks", name: "auth keys", ok: true, detail: "JWKS loads (2 keys)", fix: null },
    { key: "storage", name: "storage", ok: false, detail: "not checked: S3_SECRET_ACCESS_KEY is missing",
      fix: "Set S3_SECRET_ACCESS_KEY first (see env S3_SECRET_ACCESS_KEY)." },
    { key: "jobs", name: "jobs", ok: true, detail: "inline, no Redis", fix: null },
    { key: "cors", name: "cors", ok: false, detail: "the web site is listed with a path or trailing slash",
      fix: "Browsers send the origin only: write https://<site>.netlify.app with no slash at the end." },
    { key: "web_target", name: "web target", ok: true, detail: "NEXT_PUBLIC_INGEST_URL points at this API", fix: null },
  ];
  const failed = checks.filter((c) => !c.ok).length;
  return { ok: failed === 0, passed: checks.length - failed, failed, checks };
}
