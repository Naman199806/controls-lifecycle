/**
 * Brief 304: no floor-page string may be missing in Spanish. Reads the floor pages' source and fails on any
 * English written into them (JSX text, visible attributes, labels, messages), and on any catalog key that lacks a
 * Spanish (or English) message. A new English-only string fails here: put it in apps/web/messages/{en,es}.json.
 */
import { translator } from "../../lib/i18n/all";
import { PRIORITIES, STATUSES } from "../tickets/types";
import { NAV_SECTIONS, HOME_ITEM, phoneBar } from "../../components/shell/nav-items";
import { navLabel, navMessageKey } from "../../lib/i18n/nav-label";
import { PERSONAS } from "../personas/logic";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import ts from "typescript";
import { catalogs } from "../../lib/i18n/all";

const WEB = join(import.meta.dirname, "..", "..");

/** The floor pages of brief 304: my work, machine, capture, handover, rounds and the live strip (plus the floor app around them). */
export const FLOOR_FILES = [
  // floor app and machine
  "floor/floor-app.tsx", "floor/floor-home.tsx", "floor/floor-lists.tsx", "floor/floor-ticket.tsx", "floor/machine-card.tsx",
  "floor/fault-view.tsx", "floor/log-work.tsx", "floor/scan.tsx", "floor/ui.tsx", "floor/settings-bar.tsx",
  "floor/offline-banner.tsx", "floor/glove-ui.tsx", "floor/glove.ts",
  // live strip
  "floor/live-strip.tsx", "live/kpi-panel.tsx", "live/act-now-card.tsx", "alerts/act-now-push.tsx", "live/kpi-logic.ts",
  // my work
  "work-orders/my-orders.tsx", "work-orders/offline-orders.tsx", "personas/my-work-view.tsx", "teams/my-phone.tsx",
  "offline/offline-status.tsx", "offline/queue.ts", "offline/snapshot.ts",
  // capture
  "capture/capture-view.tsx", "capture/quick-capture.tsx", "capture/quick.ts", "capture/logic.ts",
  // handover
  "handover/handover-page.tsx", "handover/handover-card.tsx", "handover/waiting-banner.tsx", "handover/logic.ts",
  "carry/carry-block.tsx", "carry/repair-answer.tsx", "carry/close-form.tsx", "carry/temporary-list.tsx", "carry/review-section.tsx", "carry/logic.ts",
  // rounds
  "rounds/rounds-page.tsx", "rounds/run-view.tsx", "rounds/logic.ts",
  // this brief
  "floor-mode/floor-mode.tsx", "floor-mode/floor-mode-settings.tsx",
  // brief 319: stop reasons and changeover at the machine
  "stop-reasons/stops-page.tsx", "stop-reasons/stops-view.tsx", "stop-reasons/logic.ts", "stop-reasons/reason-outbox.ts",
  "changeovers/floor-view.tsx",
  // brief 385: an operator's first floor page
  "home/operator-home.tsx",
].map((f) => join("features", ...f.split("/"))).concat([
  // brief 319: the parts of the app shell a floor user sees
  "shell/app-shell.tsx", "shell/nav-search.tsx", "shell/nav-section.tsx", "shell/new-ticket-button.tsx",
  "shell/persona-menu.tsx", "shell/tenant-menu.tsx", "AuthMenu.tsx",
].map((f) => join("components", ...f.split("/"))), [join("features", "offline", "offline-bar.tsx"), join("features", "notifications", "inbox-bell.tsx")]);

/** Text that is data, or never shown on a floor page. Keep this short and say why. */
const ALLOWED: Record<string, RegExp[]> = {
  // Ticket history notes are stored records, written once in one language for every reader.
  "features/floor/outbox.ts": [/^Offline change/],
  // Values stored on the ticket (where it came from, its labels), not screen text.
  "features/capture/quick.ts": [/ captured, /],
  "features/floor/floor-ticket.tsx": [/^Floor phone$/],
  "features/rounds/rounds-page.tsx": [/^Round: /],
  // The desktop template editor's rules live in the same pure module as the phone's rules.
  "features/rounds/logic.ts": [/^A limit must/, /^A reading needs/, /^The lower limit/, /^Give at least two/, /^(Check|Machine|Area|Type|Unit|Min|Max|Choices|Normal choices|Photo of good)$/],
};

const ATTRS = new Set(["aria-label", "placeholder", "title", "alt", "label", "body", "description", "hint", "subtitle", "eyebrow", "message", "what", "newNameHint"]);
const PROPS = new Set(["label", "title", "hint", "body", "message", "description", "word"]);
/** Words that read the same everywhere: product name, units, codes. */
const NOT_WORDS = /^(Racklore|OEE|SOPs?|LOTO|PLC|MES|QR|ID|min|h|s|d|V|E-415|F-217)$/;
const hasWords = (s: string) => (s.match(/[A-Za-z]{2,}/g) ?? []).some((w) => !NOT_WORDS.test(w));

function textOf(node: ts.Node): string | null {
  if (ts.isStringLiteralLike(node)) return node.text;
  if (ts.isTemplateExpression(node)) return [node.head.text, ...node.templateSpans.map((s) => s.literal.text)].join(" {} ");
  return null;
}

/** A sentence-like literal: two words with a space, the first capitalised or ending in punctuation. Class lists and paths are not. */
const sentence = (s: string) => /(^|\s)[A-Z][a-z]+[,.:]?\s+[a-z]{2,}/.test(s) || /[a-z]{3,} [a-z]{2,}[^-]*[.?!]$/.test(s);

export function englishIn(file: string, source: string): string[] {
  const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, file.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const found: string[] = [];
  const flag = (node: ts.Node, text: string) => {
    const t = text.replace(/\s+/g, " ").trim();
    if (!t || !hasWords(t) || /^[a-z_]+\.[\w.]+$/.test(t)) return;                 // a message key, not a message
    if ((ALLOWED[file.replaceAll("\\", "/")] ?? []).some((re) => re.test(t))) return;
    found.push(`${file}:${sf.getLineAndCharacterOfPosition(node.getStart()).line + 1} ${JSON.stringify(t)}`);
  };
  const visit = (node: ts.Node, shown: boolean): void => {
    if (ts.isImportDeclaration(node) || ts.isTypeNode(node) || ts.isInterfaceDeclaration(node) || ts.isTypeAliasDeclaration(node)) return;
    if (ts.isCallExpression(node) && /^(t|cx|translate)$/.test(node.expression.getText())) return;
    if (ts.isNewExpression(node) && /Error$/.test(node.expression.getText())) return;           // developer errors
    if (ts.isJsxText(node)) return flag(node, node.text);
    if (ts.isJsxAttribute(node)) {
      const name = node.name.getText();
      if (!ATTRS.has(name) || !node.initializer) {
        if (node.initializer && ts.isJsxExpression(node.initializer)) visit(node.initializer, false);
        return;
      }
      return visit(node.initializer, true);
    }
    // Comparisons and element access use string values that are never shown.
    if (ts.isBinaryExpression(node) && /^(===|!==|==|!=)$/.test(node.operatorToken.getText())) return;
    if (ts.isElementAccessExpression(node)) return visit(node.expression, false);
    const text = textOf(node);
    if (text !== null) {
      const prop = node.parent && ts.isPropertyAssignment(node.parent) && node.parent.initializer === node ? node.parent.name.getText().replace(/["']/g, "") : "";
      if (shown || PROPS.has(prop) || sentence(text)) flag(node, text);
      if (ts.isTemplateExpression(node)) node.templateSpans.forEach((s) => visit(s.expression, shown));
      return;
    }
    if (ts.isJsxExpression(node) && node.parent && (ts.isJsxElement(node.parent) || ts.isJsxFragment(node.parent))) shown = true;
    else if (ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node) || ts.isJsxFragment(node)) shown = false;
    else if (ts.isCallExpression(node)) shown = false;
    ts.forEachChild(node, (c) => visit(c, shown));
  };
  visit(sf, false);
  return found;
}

test("the scanner catches a new English-only string", () => {
  const bad = `export const X = () => <div aria-label="Close panel">Save the round {ok ? "All sent" : null}</div>; const e = setError("Give it a short title.");`;
  assert.equal(englishIn("x.tsx", bad).length, 4);
  const good = `export const X = () => <div className={cx("min-h-14 rounded-lg", on && "font-bold")} data-testid="floor-home" role="status">{t("home.my_work")} · {n}</div>;`;
  assert.deepEqual(englishIn("x.tsx", good), []);
});

test("no floor page has English written into it", () => {
  const found = FLOOR_FILES.filter((f) => existsSync(join(WEB, f))).flatMap((f) => englishIn(f, readFileSync(join(WEB, f), "utf8")));
  assert.deepEqual(found, []);
});

test("every file on the floor list exists", () => {
  assert.deepEqual(FLOOR_FILES.filter((f) => !existsSync(join(WEB, f))), []);
});

test("every message key the floor pages use exists in English and Spanish", () => {
  const prefixes = new Set(Object.keys(catalogs.en).map((k) => k.split(".")[0]));
  const missing: string[] = [];
  for (const f of FLOOR_FILES.filter((x) => existsSync(join(WEB, x)))) {
    const src = readFileSync(join(WEB, f), "utf8");
    for (const m of src.matchAll(/"([a-z_]+)\.([\w.]+)"/g)) {
      if (!prefixes.has(m[1])) continue;
      const key = `${m[1]}.${m[2]}`;
      for (const [lang, cat] of Object.entries(catalogs)) {
        if (!(key in cat) && !(`${key}_one` in cat && `${key}_other` in cat)) missing.push(`${lang} lacks ${key} (${f})`);
      }
    }
    for (const m of src.matchAll(/`([a-z_]+\.(?:[\w]+[._])*)\$\{/g)) {
      if (!prefixes.has(m[1].split(".")[0])) continue;
      for (const [lang, cat] of Object.entries(catalogs)) if (!Object.keys(cat).some((k) => k.startsWith(m[1]))) missing.push(`${lang} has nothing under ${m[1]} (${f})`);
    }
  }
  assert.deepEqual(missing, []);
});

test("every ticket status and priority has a label in both languages (keys built from a value are not seen above)", () => {
  const keys = [...STATUSES.map((s) => `ticket_status.${s}`), ...PRIORITIES.map((p) => `priority.${p}`)];
  for (const l of ["en", "es"] as const) assert.deepEqual(keys.filter((k) => translator(l)(k) === k), [], l);
});

test("every menu name in the shell reads the same in English and has a Spanish message", () => {
  const items = [HOME_ITEM, ...NAV_SECTIONS.flatMap((s) => s.items), ...PERSONAS.flatMap((p) => phoneBar(p))];
  const labels = [...new Set([...NAV_SECTIONS.map((s) => s.label), ...items.map((i) => i.label)])];
  const en = translator("en");
  const es = catalogs.es;
  assert.deepEqual(labels.filter((l) => navLabel(en, l) !== l), [], "English menu names must not change");
  assert.deepEqual(labels.filter((l) => !(navMessageKey(l) in es)), [], "menu names with no Spanish");
  assert.equal(navLabel(translator("es"), "My queue"), "My queue", "a person's own pin name is left alone");
});
