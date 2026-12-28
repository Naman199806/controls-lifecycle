/** Brief 367: the plant PC lines, from the generated API types. */
import type { components } from "../../lib/api/schema";

type S = components["schemas"];
export type PlantPc = S["PlantPcOut"];
export type Problem = S["PlantPcProblemOut"];
export type PlantPcList = S["PlantPcList"];
