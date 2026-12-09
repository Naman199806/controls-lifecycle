"use client";
/** Turn Web Push on or off for this phone (brief 129). The service worker handlers live in ./push-sw.js; the app's
 *  worker loads them with importScripts("/alerts-push-sw.js") (see the PR's integration notes). The VAPID public key
 *  comes from NEXT_PUBLIC_VAPID_PUBLIC_KEY. Nothing is sent without the person pressing the button. */
import { addPushSubscription, removePushSubscription } from "./api";
import { pushSupport, urlBase64ToBytes } from "./logic";

export type PushState = "unsupported" | "no_key" | "denied" | "off" | "on";
const KEY = process.env.NEXT_PUBLIC_VAPID_PUBLIC_KEY ?? "";
const SW = "/sw.js";

async function registration(): Promise<ServiceWorkerRegistration> {
  return (await navigator.serviceWorker.getRegistration()) ?? navigator.serviceWorker.register(SW);
}

export async function pushState(): Promise<PushState> {
  if (typeof window === "undefined" || !pushSupport(window as never)) return "unsupported";
  if (!KEY) return "no_key";
  if (Notification.permission === "denied") return "denied";
  const sub = await (await registration()).pushManager.getSubscription();
  return sub ? "on" : "off";
}

export async function enablePush(): Promise<PushState> {
  if (!pushSupport(window as never)) return "unsupported";
  if (!KEY) return "no_key";
  if ((await Notification.requestPermission()) !== "granted") return "denied";
  const reg = await registration();
  const sub = (await reg.pushManager.getSubscription())
    ?? (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToBytes(KEY) as BufferSource }));
  const j = sub.toJSON();
  await addPushSubscription({ endpoint: sub.endpoint, p256dh: j.keys?.p256dh ?? "", auth: j.keys?.auth ?? "", user_agent: navigator.userAgent.slice(0, 300) });
  return "on";
}

export async function disablePush(): Promise<PushState> {
  const sub = await (await registration()).pushManager.getSubscription();
  if (sub) { await removePushSubscription(sub.endpoint).catch(() => undefined); await sub.unsubscribe(); }
  return "off";
}
