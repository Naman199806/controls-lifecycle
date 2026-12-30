"use client";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import type { User } from "@supabase/supabase-js";
import { forgetSharedReads, setAccessTokenProvider, setSessionExpiredHandler } from "@/lib/api/client";
import { loginUrlFor } from "./session-expiry";
import { AUTH_ENABLED } from "./config";
import { supabaseBrowser } from "./browser-client";

interface AuthState {
  enabled: boolean;
  user: User | null;
  ready: boolean;
  signOut: () => Promise<void>;
}

// Registered when this module loads, not in an effect: a child's effect runs before its parent's, so the shell's
// first requests of every page load went out with no token and came back 401.
if (AUTH_ENABLED && typeof window !== "undefined") {
  setAccessTokenProvider(async () => (await (await supabaseBrowser())?.auth.getSession())?.data.session?.access_token ?? null);
}

const AuthContext = createContext<AuthState>({ enabled: false, user: null, ready: true, signOut: async () => {} });

/** Tracks the Supabase session and feeds its access token to the API client as `Authorization: Bearer`. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(!AUTH_ENABLED);

  useEffect(() => {
    let off: (() => void) | undefined;
    let gone = false;
    void supabaseBrowser().then((sb) => {
      if (!sb || gone) return;
      sb.auth.getUser().then(({ data }) => {
        setUser(data.user);
        setReady(true);
      });
      // The session is known as soon as the cookie is read; asking the sign-in server again only confirms it.
      let who: string | null | undefined;
      const { data } = sb.auth.onAuthStateChange((_event, session) => {
        const now = session?.user.id ?? null;
        if (who !== undefined && who !== now) forgetSharedReads();
        who = now;
        setUser(session?.user ?? null);
        setReady(true);
      });
      off = () => data.subscription.unsubscribe();
    });
    return () => {
      gone = true;
      off?.();
    };
  }, []);

  const router = useRouter();
  // Session ended mid-task: sign in again, then land on this same page. Drafts live in local storage, so they are still there.
  // Only while someone is signed in: a 401 before sign-in (or on the sign-in page) is not an expired session.
  const signedIn = user != null;
  useEffect(() => {
    if (!AUTH_ENABLED || !signedIn) return;
    let fired = false;
    setSessionExpiredHandler(() => {
      if (fired || window.location.pathname.startsWith("/login")) return;
      // A 401 can also be a request sent before the token was ready (right after sign-in). Only a session that is
      // really gone or past its expiry sends the person to sign in again.
      void supabaseBrowser().then(async (sb) => {
        const session = sb ? (await sb.auth.getSession()).data.session : null;
        const live = session != null && (session.expires_at ?? 0) * 1000 > Date.now();
        if (live || fired) return;
        fired = true;
        router.replace(loginUrlFor(window.location.pathname, window.location.search));
      });
    });
    return () => setSessionExpiredHandler(undefined);
  }, [router, signedIn]);
  const signOut = async () => {
    await (await supabaseBrowser())?.auth.signOut();
    router.replace("/login");
    router.refresh();
  };

  return <AuthContext.Provider value={{ enabled: AUTH_ENABLED, user, ready, signOut }}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
