import { NextResponse, type NextRequest } from "next/server";
import { AUTH_ENABLED } from "@/lib/auth/config";
import { safeNext } from "@/lib/auth/paths";
import { supabaseServer } from "@/lib/auth/server-client";

/** OAuth / magic-link landing: trade the one-time code for a session cookie, then go to `next`. */
export async function GET(request: NextRequest) {
  const url = request.nextUrl;
  const next = safeNext(url.searchParams.get("next"));
  const code = url.searchParams.get("code");
  if (!AUTH_ENABLED) return NextResponse.redirect(new URL(next, url.origin));
  if (code) {
    const sb = await supabaseServer();
    const { error } = await sb.auth.exchangeCodeForSession(code);
    if (!error) return NextResponse.redirect(new URL(next, url.origin));
  }
  const back = new URL("/login", url.origin);
  back.searchParams.set("error", "This sign-in link has expired or was already used. Request a new one.");
  back.searchParams.set("next", next);
  return NextResponse.redirect(back);
}
