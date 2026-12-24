/**
 * A file passed from "Add your files" to the screen that reads it (brief 329). Held in memory only: it survives a
 * client-side navigation and nothing else, and is taken once.
 */
import type { KindKey } from "./detect";

export type Slot =
  | "plc" | "robot" | "mes" | "assets" | "work_orders" | "storeroom" | "process" | "hmi_alarm_map" | "hmi_alarm_log"
  | "pm_tasks" | "manual" | "machine_model" | "floor_plan" | "plant_plan";

export const SLOT_OF: Record<KindKey, Slot> = {
  rockwell_l5x: "plc", siemens_aml: "plc", mitsubishi_gx: "plc", robot_program: "robot", robot_alarms: "robot",
  mes_downtime: "mes", mes_production: "mes", asset_register: "assets", work_orders: "work_orders",
  storeroom: "storeroom", process_data: "process", hmi_alarm_map: "hmi_alarm_map", hmi_alarm_log: "hmi_alarm_log",
  pm_tasks: "pm_tasks", manual: "manual", machine_model: "machine_model", floor_plan: "floor_plan",
  plant_plan: "plant_plan",
};

let waiting: { slot: Slot; file: File } | null = null;

export function offer(slot: Slot, file: File): void { waiting = { slot, file }; }

export const peek = (slot: Slot): boolean => waiting?.slot === slot;

export function take(slot: Slot): File | null {
  if (waiting?.slot !== slot) return null;
  const { file } = waiting;
  waiting = null;
  return file;
}
