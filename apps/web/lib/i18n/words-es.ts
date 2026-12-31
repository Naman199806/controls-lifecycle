/** Every Spanish message in one object: what app/i18n/es.json serves. Never import this from a page or the shell, or the
 *  words travel on every page again (loading.test.ts checks the shared modules). */
import es from "./es.json" with { type: "json" };
import floor from "../../messages/es.json" with { type: "json" };
import connect from "../../messages/connect/es.json" with { type: "json" };
import counter from "../../messages/counter/es.json" with { type: "json" };
import kpilive from "../../messages/kpilive/es.json" with { type: "json" };
import partsread from "../../messages/partsread/es.json" with { type: "json" };
import ophome from "../../messages/ophome/es.json" with { type: "json" };
import machinetest from "../../messages/machinetest/es.json" with { type: "json" };
import identity from "../../messages/identity/es.json" with { type: "json" };
import beforevisit from "../../messages/beforevisit/es.json" with { type: "json" };
import apikeys from "../../messages/apikeys/es.json" with { type: "json" };
import source from "../../messages/source/es.json" with { type: "json" };
import shell from "../../messages/shell/es.json" with { type: "json" };
import settingsnav from "../../messages/settingsnav/es.json" with { type: "json" };
import rawkept from "../../messages/rawkept/es.json" with { type: "json" };
import changeovervalues from "../../messages/changeovervalues/es.json" with { type: "json" };

import signin from "../../messages/signin/es.json" with { type: "json" };
import setup from "../../messages/setup/es.json" with { type: "json" };
import upload from "../../messages/upload/es.json" with { type: "json" };
import reading from "../../messages/reading/es.json" with { type: "json" };

export const spanish: Record<string, string> = { ...es, ...floor, ...connect, ...counter, ...kpilive, ...partsread, ...ophome, ...machinetest, ...identity, ...apikeys, ...source, ...shell, ...settingsnav, ...rawkept, ...beforevisit, ...changeovervalues, ...signin, ...setup, ...upload, ...reading };
