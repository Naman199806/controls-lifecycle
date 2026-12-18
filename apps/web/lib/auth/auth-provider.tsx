"use client";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import type { User } from "@supabase/supabase-js";
import { setAccessTokenProvider, setSessionExpiredHandler } from "@/lib/api/client";
import { loginUrlFor } from "./session-expiry";
import { AUTH_ENABLED } from "./config";
import { supabaseBrowser } from "./browser-client";

interface AuthState {
  enabled: boolean;
  user: User | null;
  ready: boolean;
  signOut: () => Promise<void>;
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
      setAccessTokenProvider(async () => (await sb.auth.getSession()).data.session?.access_token ?? null);
      sb.auth.getUser().then(({ data }) => {
        setUser(data.user);
        setReady(true);
      });
      const { data } = sb.auth.onAuthStateChange((_event, session) => setUser(session?.user ?? null));
      off = () => {
        data.subscription.unsubscribe();
        setAccessTokenProvider(undefined);
      };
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
      fired = true;
      router.replace(loginUrlFor(window.location.pathname, window.location.search));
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
