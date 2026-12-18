/** Brief 260: a refused ticket change goes back to the earlier ticket; a newer change to it is not wiped. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { refusalText, restoreTicket } from "./rollback";
import type { Ticket } from "./types";

const t = (id: string, status: string) => ({ id, number: id.toUpperCase(), status }) as unknown as Ticket;

test("the earlier ticket replaces the optimistic one, others stay", () => {
  const before = [t("a", "open"), t("b", "open")];
  const shown = [t("a", "done"), t("b", "open")];
  const back = restoreTicket(shown, before, "a", true);
  assert.equal(back[0].status, "open");
  assert.equal(back[1], shown[1]);
});

test("a newer change to the same ticket is left alone", () => {
  const shown = [t("a", "waiting")];
  assert.equal(restoreTicket(shown, [t("a", "open")], "a", false), shown);
});

test("a ticket the list lost is put back; an unknown id changes nothing", () => {
  assert.equal(restoreTicket([], [t("a", "open")], "a", true)[0].status, "open");
  const shown = [t("a", "done")];
  assert.equal(restoreTicket(shown, [], "a", true), shown);
});

test("refusal text says why and that it was undone", () => {
  assert.equal(refusalText("Locked by a steward", "T-12", true), "Locked by a steward. Ticket T-12 is back as it was.");
  assert.equal(refusalText("Locked.", 12, false), "Locked.");
});
