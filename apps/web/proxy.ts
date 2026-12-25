import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { AUTH_ENABLED, SUPABASE_ANON_KEY, SUPABASE_URL } from "@/lib/auth/config";
import { isPublicPath } from "@/lib/auth/paths";
import { embedFramePolicy, isEmbedPanelPath } from "@/features/embed/frame-policy";

/** Refreshes the Supabase session cookie and sends signed-out users to /login. No-op in mock mode. */
export async function proxy(request: NextRequest) {
  if (isEmbedPanelPath(request.nextUrl.pathname)) {
    // Embeddable panels (brief 117): frame-ancestors from the token's allowed origins.
    const r = NextResponse.next();
    r.headers.set("Content-Security-Policy", await embedFramePolicy(request.nextUrl.search, process.env.NEXT_PUBLIC_INGEST_URL));
    return r;
  }
  if (!AUTH_ENABLED) return NextResponse.next();
  let response = NextResponse.next({ request });
  const sb = createServerClient(SUPABASE_URL, SUPABASE_ANON_KEY, {
    cookies: {
      getAll: () => request.cookies.getAll(),
      setAll: (list) => {
        for (const { name, value } of list) request.cookies.set(name, value);
        response = NextResponse.next({ request });
        for (const { name, value, options } of list) response.cookies.set(name, value, options);
      },
    },
  });
  const { data } = await sb.auth.getUser();
  const { pathname, search } = request.nextUrl;
  if (!data.user && !isPublicPath(pathname)) {
    const login = request.nextUrl.clone();
    login.pathname = "/login";
    login.search = "";
    login.searchParams.set("next", `${pathname}${search}`);
    return NextResponse.redirect(login);
  }
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|i18n/|favicon.ico|.*\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)"],
};
