/** Robot section of the machine page (GET /machines/{id}/robot, brief 74). Types come from the API contract. */
import type { components } from "@/lib/api/schema";

export type RobotSection = components["schemas"]["RobotSection"];
export type RobotProgram = components["schemas"]["RobotProgramOut"];
export type RobotAlarm = components["schemas"]["RobotAlarmOut"];
export type RobotController = components["schemas"]["RobotController"];
