import { test } from "node:test";
import assert from "node:assert/strict";
import { SELF_ONLY, embedFramePolicy, isEmbedPanelPath } from "./frame-policy";

const TOKEN = "emb_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_ab";
const reply = (status: number, body: unknown) => (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;

test("only the panel pages get the token's policy", () => {
  assert.equal(isEmbedPanelPath("/embed/machine/abc"), true);
  assert.equal(isEmbedPanelPath("/embed/line/abc/"), true);
  assert.equal(isEmbedPanelPath("/embed/setup"), false);
  assert.equal(isEmbedPanelPath("/machines/abc"), false);
});

test("allowed origins become frame-ancestors", async () => {
  const v = await embedFramePolicy(`?t=${TOKEN}`, "https://api.test", reply(200, { frame_ancestors: "'self' https://acme.maintainx.com https://teams.microsoft.com" }));
  assert.equal(v, "frame-ancestors 'self' https://acme.maintainx.com https://teams.microsoft.com");
});

test("anything odd falls back to self only", async () => {
  assert.equal(await embedFramePolicy("", "https://api.test", reply(200, {})), SELF_ONLY);
  assert.equal(await embedFramePolicy(`?t=${TOKEN}`, undefined, reply(200, {})), SELF_ONLY);
  assert.equal(await embedFramePolicy(`?t=${TOKEN}`, "https://api.test", reply(401, { detail: "no" })), SELF_ONLY);
  assert.equal(await embedFramePolicy(`?t=${TOKEN}`, "https://api.test", reply(200, { frame_ancestors: "* ; script-src *" })), SELF_ONLY);
  const boom = (async () => { throw new Error("down"); }) as unknown as typeof fetch;
  assert.equal(await embedFramePolicy(`?t=${TOKEN}`, "https://api.test", boom), SELF_ONLY);
});
