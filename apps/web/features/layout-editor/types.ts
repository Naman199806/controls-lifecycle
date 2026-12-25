/** Brief 307's shapes, from the generated contract. The editor edits a `Drawing`: the whole layout, as it is saved. */
import type { components } from "../../lib/api/schema";

type S = components["schemas"];

export type Drawing = Required<Omit<S["LineLayoutDrawingBody"], "background" | "items" | "links">> & {
  background: S["LineLayoutBackgroundBody"] | null;
  items: Item[];
  links: Link[];
};
/** `locked` (brief 350) is left out of a new item: not locked. */
export type Item = Required<Omit<S["LineLayoutItemBody"], "machine_id" | "locked">> & { machine_id: string | null; locked?: boolean };
export type Link = Required<Omit<S["LineLayoutLinkBody"], "buffer_units">> & { buffer_units: number | null };
export type Kind = Item["kind"];
export type LinkKind = Link["kind"];
export type Point = [number, number];
export type Layout = S["LineLayoutOut"];
export type Version = S["LineLayoutVersionOut"];
export type Issue = S["LineLayoutIssueOut"];
export interface Saved { layout: Layout; issues: Issue[] }
