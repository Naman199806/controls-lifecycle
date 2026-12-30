/**
 * "Before the visit" (brief 378): every rule behind the answer is in this file, and every rule names the document it
 * comes from. Fixed rules, no AI. They cover only the drivers we have (docs/collector.md, docs/connect). A model we do
 * not know is "ask us", never a yes. The words are keys into messages/beforevisit.
 */
export type Maker = "rockwell" | "siemens" | "mitsubishi" | "other" | "unsure";
export type Server = "opcua" | "mqtt" | "none" | "unsure";
export type YesNo = "yes" | "no" | "unsure";

/** What the shop answers: seven questions, none needs a programmer. */
export interface Answers { maker: Maker | ""; model: string; server: Server | ""; port: YesNo | ""; approver: string; pc: YesNo | ""; counter: YesNo | "" }
export const EMPTY: Answers = { maker: "", model: "", server: "", port: "", approver: "", pc: "", counter: "" };

export interface Cite { doc: string; heading: string }
const GUIDE = "docs/connect/field-guide.md";
export const CITES = {
  models: { doc: GUIDE, heading: "Which controllers we can read" },
  visit: { doc: GUIDE, heading: "Before the visit" },
  plc: { doc: "docs/collector.md", heading: "Reading PLCs directly (brief 280)" },
  opcua: { doc: "docs/connect/opcua.md", heading: "Create a read-only user on the server" },
  mqtt: { doc: "docs/connect/mqtt.md", heading: "Broker account" },
} satisfies Record<string, Cite>;

export type Route = "logix" | "s7new" | "s7old" | "mc" | "opcua" | "mqtt";
export type Verdict = "can" | "can_if" | "cannot" | "ask";
export interface Line { key: string; cite: Cite }

interface Family {
  id: string; maker: Maker;
  /** Matched against the model, upper case, spaces removed, and against each word of it. */
  match: RegExp[];
  route: Route | null;          // null: we have no driver for it
  needs?: Line;                 // something extra in the cabinet
}

export const FAMILIES: Family[] = [
  { id: "logix-l8", maker: "rockwell", match: [/^1756-L8/], route: "logix" },
  { id: "logix-compact", maker: "rockwell", match: [/^5069-L[0-9]/, /^1769-L[0-9]{2}E/], route: "logix" },
  { id: "logix-chassis", maker: "rockwell", match: [/^1756-L[67]/], route: "logix", needs: { key: "ethernet_module", cite: CITES.models } },
  { id: "micro", maker: "rockwell", match: [/^2080-/, /^MICRO8/, /^17(47|61|62|63|64|66)-/, /^MICROLOGIX/, /^SLC/], route: null },
  { id: "s7-1200", maker: "siemens", match: [/S7-?12[0-9]{2}/, /CPU12[0-9]{2}/, /^6ES721[1-7]-1(AG|BG|HG|AE|BE|HE)(31|40)/], route: "s7new" },
  { id: "s7-1500", maker: "siemens", match: [/S7-?15[0-9]{2}/, /CPU15[0-9]{2}/, /^6ES751/], route: "s7new" },
  { id: "s7-300", maker: "siemens", match: [/S7-?[34][0-9]{2}/, /CPU[34]1[0-9]/, /^6ES7[34]1[0-9]-/], route: "s7old", needs: { key: "s7_port", cite: CITES.models } },
  { id: "s7-small", maker: "siemens", match: [/LOGO/, /^6ED1/, /S7-?2[0-9]{2}/, /CPU22[0-9]/], route: null },
  { id: "iq-r", maker: "mitsubishi", match: [/^R(00|01|02|04|08|16|32|120)(EN|PSF|PS|P|SF|S)?CPU/], route: "mc" },
  { id: "iq-f", maker: "mitsubishi", match: [/^FX5(U|UC|UJ|S)?-/, /^FX5(U|UC|UJ|S)$/], route: "mc" },
  { id: "q-ethernet", maker: "mitsubishi", match: [/^Q[0-9]{2,3}(UDEH|UDE|UDPV|UDV)CPU/], route: "mc" },
  { id: "fx-old", maker: "mitsubishi", match: [/^FX[0-3](G|GC|N|NC|S|U|UC)?-/], route: null },
];

export function family(maker: Maker | "", model: string): Family | null {
  const words = model.toUpperCase().split(/[\s,;()/]+/).filter(Boolean);
  const texts = [words.join(""), ...words, ...words.slice(1).map((w, i) => words[i] + w)];
  return FAMILIES.find((f) => f.maker === maker && f.match.some((m) => texts.some((t) => m.test(t)))) ?? null;
}

/** What has to be switched on in the controller (or its server), and by whom. */
const SWITCH_ON: Record<Route, Line> = {
  logix: { key: "on_logix", cite: CITES.plc },
  s7new: { key: "on_s7new", cite: CITES.plc },
  s7old: { key: "on_s7old", cite: CITES.plc },
  mc: { key: "on_mc", cite: CITES.plc },
  opcua: { key: "on_opcua", cite: CITES.opcua },
  mqtt: { key: "on_mqtt", cite: CITES.mqtt },
};
/** Routes where nothing works until someone changes a setting. */
const NEEDS_SETTING: Route[] = ["s7new", "mc", "opcua", "mqtt"];

export interface Outcome { verdict: Verdict; route: Route | null; switchOn: Line[]; conditions: Line[]; cannot: Line[]; note: Line | null }

export function decide(a: Answers): Outcome {
  const f = family(a.maker, a.model);
  const served = a.server === "opcua" || a.server === "mqtt" ? a.server : null;
  const always: Line[] = [{ key: "no_reasons", cite: CITES.visit }, { key: "no_history", cite: CITES.visit }];
  const none = (verdict: Verdict, note: string): Outcome =>
    ({ verdict, route: null, switchOn: [], conditions: [], cannot: always, note: { key: note, cite: CITES.models } });

  if (!f) return none("ask", served ? "ask_with_server" : "ask_model");
  const route: Route | null = served ?? f.route;            // a server that already runs is read first
  if (!route) return none("cannot", "no_driver");

  const switchOn = [SWITCH_ON[route]];
  const conditions: Line[] = [];
  if (!served && f.needs) switchOn.push(f.needs);
  if (NEEDS_SETTING.includes(route)) conditions.push({ key: `if_${route}`, cite: SWITCH_ON[route].cite });
  if (route === "s7old") conditions.push({ key: "if_s7old", cite: CITES.models });
  if (!served && f.id === "logix-chassis") conditions.push({ key: "if_ethernet_module", cite: CITES.models });
  if (!served && a.port !== "yes") conditions.push({ key: a.port === "no" ? "if_port_no" : "if_port_unsure", cite: CITES.visit });
  if (a.pc !== "yes") conditions.push({ key: "if_pc", cite: CITES.visit });
  if (!a.approver.trim()) conditions.push({ key: "if_approver", cite: CITES.visit });

  const cannot = [...always];
  if (a.counter !== "yes") cannot.unshift({ key: a.counter === "no" ? "no_counter" : "counter_unsure", cite: CITES.visit });
  if (!served) cannot.push({ key: "no_tag_list", cite: CITES.plc });
  return { verdict: conditions.length ? "can_if" : "can", route, switchOn, conditions, cannot, note: null };
}

/** The questions still unanswered. The model and the name may be left empty: that changes the answer, not the form. */
export function missing(a: Answers): (keyof Answers)[] {
  return (["maker", "server", "port", "pc", "counter"] as const).filter((k) => !a[k]);
}
