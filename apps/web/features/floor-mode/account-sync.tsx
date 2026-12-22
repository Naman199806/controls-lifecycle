"use client";
/** Mounted once in the app shell: keeps this browser's floor settings in step with the signed-in person's account
 *  (brief 319; the rules are in ./account). Draws nothing. Without sign-in (the demo) it does nothing. */
import { useEffect } from "react";
import { api, API_CONFIGURED } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { supabaseBrowser } from "@/lib/auth/browser-client";
import { refreshLocale } from "@/lib/i18n/current-locale";
import { onChoice } from "@/lib/settings-choice";
import { useTenant } from "@/features/tenants/tenant-provider";
import { endAccount, pushPending, recordChoice, syncAccount, type AccountIo, type AccountSettings } from "./account";
import { refreshDeviceMode } from "./device";

const URL = "/me/floor-settings";
const io: AccountIo = { get: () => api.get<AccountSettings>(URL), put: (body) => api.put(URL, { body }) };

const redraw = () => { refreshLocale(); refreshDeviceMode(); };

export function AccountSettingsSync() {
  const { enabled, user, ready } = useAuth();
  const { active } = useTenant();
  const who = user?.id ?? null;
  const tenant = active?.id ?? null;

  useEffect(() => {
    if (!enabled || !ready || !API_CONFIGURED) return;
    let store: Storage;
    try { store = window.localStorage; } catch { return; }      // blocked storage: nothing cached to keep in step
    // Recorded for whoever's account this browser holds (nobody: ignored). With no signal the provider may not know
    // the user although the session still stands, so this does not wait for `who`.
    const off = onChoice((c) => { recordChoice(store, c); if (who) void pushPending(store, who, io); });
    if (!who) {
      // Offline, the server cannot confirm who is signed in: only a session that is really gone gives the device back.
      void supabaseBrowser().then(async (sb) => {
        const got = await sb?.auth.getSession();
        if (got && !got.error && !got.data.session) { endAccount(store); redraw(); }
      });
      return off;
    }
    const sync = () => void syncAccount(store, who, io).then(redraw);
    sync();
    window.addEventListener("online", sync);
    return () => { window.removeEventListener("online", sync); off(); };
  }, [enabled, ready, who, tenant]);

  return null;
}
