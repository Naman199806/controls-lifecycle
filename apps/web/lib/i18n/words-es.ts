/** Every Spanish message in one object: what app/i18n/es.json serves. Never import this from a page or the shell, or the
 *  words travel on every page again (loading.test.ts checks the shared modules). */
import es from "./es.json" with { type: "json" };
import floor from "../../messages/es.json" with { type: "json" };
import connect from "../../messages/connect/es.json" with { type: "json" };
import kpilive from "../../messages/kpilive/es.json" with { type: "json" };
import machinetest from "../../messages/machinetest/es.json" with { type: "json" };
<<<<<<< HEAD
import identity from "../../messages/identity/es.json" with { type: "json" };
=======
import beforevisit from "../../messages/beforevisit/es.json" with { type: "json" };
>>>>>>> origin/Naman199806/378-Know-before-you-go
import apikeys from "../../messages/apikeys/es.json" with { type: "json" };
import source from "../../messages/source/es.json" with { type: "json" };
import shell from "../../messages/shell/es.json" with { type: "json" };
import settingsnav from "../../messages/settingsnav/es.json" with { type: "json" };
import rawkept from "../../messages/rawkept/es.json" with { type: "json" };

<<<<<<< HEAD
<<<<<<< HEAD
export const spanish: Record<string, string> = { ...es, ...floor, ...connect, ...kpilive, ...machinetest, ...apikeys, ...source, ...shell, ...settingsnav, ...rawkept };
=======
export const spanish: Record<string, string> = { ...es, ...floor, ...connect, ...kpilive, ...machinetest, ...identity, ...apikeys, ...source, ...shell, ...settingsnav };
>>>>>>> origin/Naman199806/377-The-PLC-says-who-it-is
=======
export const spanish: Record<string, string> = { ...es, ...floor, ...connect, ...kpilive, ...machinetest, ...apikeys, ...source, ...shell, ...settingsnav, ...beforevisit };
>>>>>>> origin/Naman199806/378-Know-before-you-go
