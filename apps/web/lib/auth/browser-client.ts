"use client";
import type { SupabaseClient } from "@supabase/supabase-js";
import { AUTH_ENABLED, SUPABASE_ANON_KEY, SUPABASE_URL } from "./config";

let client: Promise<SupabaseClient> | null = null;

/**
 * Browser Supabase client (cookie-backed session), or null in mock mode.
 * Brief 245: the library (about 600 kB of source) loads on first use, so it never sits in a page's first-load JS,
 * and a mock build (no Supabase env vars) doesn't ship it at all.
 */
export async function supabaseBrowser(): Promise<SupabaseClient | null> {
  if (!AUTH_ENABLED) return null;
  client ??= import("@supabase/ssr").then((m) => m.createBrowserClient(SUPABASE_URL, SUPABASE_ANON_KEY));
  return client;
}
