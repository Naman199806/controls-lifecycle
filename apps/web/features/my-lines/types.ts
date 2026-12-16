/** My lines (brief 233): the API's shapes, from contracts/openapi.json. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type LineCardData = S["MyLineCard"];
export type MyLines = S["MyLinesOut"];
export type MyLine = S["MyLineOut"];
export type LineItem = S["MyLineItem"];
export type LinePerson = S["MyLinePerson"];
