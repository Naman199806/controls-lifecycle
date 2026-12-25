/** Which shape a machine without its own model is drawn with in 3D (brief 338). A fixed rule suggests it from the
 *  machine's name, then its type; a person's choice on the machine's card wins. Unknown stays a plain block. Pure. */

export const SHAPES = [
  "filler", "press", "labeller", "robot", "cnc", "oven", "tank", "conveyor", "table", "gate", "case_packer",
  "palletizer", "wrapper", "cabinet", "generic",
] as const;
export type Shape = (typeof SHAPES)[number];
/** What a person can choose: a shape, or a plain block. */
export type ShapeChoice = Shape | "block";

export const SHAPE_LABELS: Record<ShapeChoice, string> = {
  filler: "Filler", press: "Capper or press", labeller: "Labeller", robot: "Robot cell", cnc: "CNC machine",
  oven: "Oven or tunnel", tank: "Tank", conveyor: "Conveyor", table: "Table", gate: "Inspection gate",
  case_packer: "Case packer", palletizer: "Palletizer", wrapper: "Wrapper", cabinet: "Cabinet",
  generic: "General machine", block: "Plain block",
};

/** Words in the name, the most telling first: "Label check" is an inspection gate, "Filler PLC cell" a filler. Each
 *  matches from the start of a word, so "compressor" is not a press. */
const BY_NAME: [RegExp, Shape][] = [
  [/\b(de)?palleti[sz]/, "palletizer"],
  [/\b(check|inspect|vision|detector|reject|x-?ray|gate|scale)|weigher\b/, "gate"],
  [/\b(wrap|strapp)/, "wrapper"],
  [/\b(label|coder|date cod|printer)/, "labeller"],
  [/\b(case (pack|erect|seal)|cartoner|caser\b|packer)/, "case_packer"],
  [/\bfill/, "filler"],
  [/\b(capp|press\b|presses\b|seamer|crimp)/, "press"],
  [/\brobot/, "robot"],
  [/\b(cnc|lathe|milling|machining)/, "cnc"],
  [/\b(oven|tunnel|furnace|kiln|dryer|cooler|pasteuri[sz])/, "oven"],
  [/\b(tank|mixer|vessel|silo|kettle|reactor|boiler)/, "tank"],
  [/\btable\b/, "table"],
  [/\b(conveyor|infeed|outfeed|accumulat|elevator|transfer)/, "conveyor"],
  [/\b(cabinet|mcc\b|switchgear|panel\b|plc\b|ups\b)/, "cabinet"],
];

/** The equipment types (`data/taxonomy/equipment.yml`). "other" says nothing, so it is left out. */
const BY_TYPE: Record<string, Shape> = {
  plc_cell: "cabinet", electrical_distribution: "cabinet", robot_cell: "robot", cnc_machine: "cnc", servo_press: "press",
  conveyor: "conveyor", boiler: "tank", vision_system: "gate", test_measurement: "gate", packaging: "case_packer",
  motion_drive: "generic", compressor: "generic", pump: "generic", hydraulic_unit: "generic", pneumatics: "generic",
  hvac_chiller: "generic", injection_molding: "generic", ultrasonic_welder: "generic", welding: "generic",
  powder_coating: "generic", material_handling: "generic", power_tools: "generic", lab_instrument: "generic",
};

export function suggestShape(name: string, type: string | null): Shape | null {
  const words = name.toLowerCase();
  return BY_NAME.find(([pattern]) => pattern.test(words))?.[1] ?? BY_TYPE[type ?? ""] ?? null;
}

/** What is drawn: the person's choice, else the suggestion. Null is a plain block. */
export function shapeDrawn(name: string, type: string | null, chosen: ShapeChoice | null): Shape | null {
  if (chosen) return chosen === "block" ? null : chosen;
  return suggestShape(name, type);
}
