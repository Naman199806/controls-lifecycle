/** Brief 307's shapes, from the generated contract. The editor edits a `Drawing`: the whole layout, as it is saved. */
import type { components } from "../../lib/api/schema";

type S = components["schemas"];

export type Drawing = Required<Omit<S["LineLayoutDrawingBody"], "background" | "items" | "links">> & {
  background: S["LineLayoutBackgroundBody"] | null;
  items: Item[];
  links: Link[];
};
type Body = S["LineLayoutItemBody"];
export type Part = NonNullable<Body["part"]>;
export type SizeSource = NonNullable<Body["size_source"]>;
export type Item = Required<Omit<Body, "machine_id" | "locked" | "part" | "size_source" | "size_note" | "clear_mm">> & {
  machine_id: string | null;
  /** Brief 350: left out of a new item: not locked. */
  locked?: boolean;
  /** Brief 352: what a wall or area is, and where a machine's size came from. Absent on drawings from before. */
  part?: Part | null;
  size_source?: SizeSource | null;
  size_note?: string;
  clear_mm?: number;
};
/** Brief 351: the conveyor that draws a link, how wide it is, and the corners a person dragged. */
export type Belt = Required<NonNullable<S["LineLayoutLinkBody"]["belt"]>>;
export type Link = Required<Omit<S["LineLayoutLinkBody"], "buffer_units" | "belt">> & { buffer_units: number | null; belt?: Belt | null };
export type Kind = Item["kind"];
export type LinkKind = Link["kind"];
export type Point = [number, number];
export type Layout = S["LineLayoutOut"];
export type Version = S["LineLayoutVersionOut"];
export type Review = S["LineLayoutReviewOut"];
export type Issue = S["LineLayoutIssueOut"];
export interface Saved { layout: Layout; issues: Issue[] }
