/** The Spanish words as one file (brief 348), made at build time. Public: it holds interface words only. */
import { spanish } from "@/lib/i18n/words-es";

export function GET() {
  return Response.json(spanish, { headers: { "Cache-Control": "public, max-age=0, must-revalidate" } });
}
