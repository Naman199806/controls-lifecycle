/** Supabase Auth is on only when both env vars are set; otherwise the app runs in mock mode with no login. */
export const SUPABASE_URL = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
export const SUPABASE_ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "";
export const AUTH_ENABLED = !!(SUPABASE_URL && SUPABASE_ANON_KEY);
