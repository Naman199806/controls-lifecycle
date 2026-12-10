/** Go-live doctor (brief 138): which API this web build calls. The doctor (GET /admin/doctor on the API) fetches it
 *  to check that NEXT_PUBLIC_INGEST_URL points at itself. The value is already public (it is in the browser bundle);
 *  only its origin is returned. Baked in at build time, like every NEXT_PUBLIC_ variable. */
export function GET() {
  let origin = "";
  try {
    const raw = process.env.NEXT_PUBLIC_INGEST_URL;
    origin = raw ? new URL(raw).origin : "";
  } catch {
    origin = "";
  }
  return Response.json({ ingest_url: origin }, { headers: { "Cache-Control": "no-store" } });
}
