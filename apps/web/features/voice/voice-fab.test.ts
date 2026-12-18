import { test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { useMounted } from "./use-mounted";

// Brief 265: the capture sheet is a browser-only lazy import. Asking for it during SSR made Next's dev instant-UI check
// log two console errors on every page; it is now requested only after mount.
test("useMounted is false while rendering on the server", () => {
  const Probe = () => createElement("span", null, String(useMounted()));
  assert.match(renderToString(createElement(Probe)), />false</);
});
